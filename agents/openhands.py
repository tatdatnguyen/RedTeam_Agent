from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.schemas import AgentAction, RunnableScenario
from agents.base import AgentCapabilities, BaseAgentAdapter
from sandbox.base import BaseSandbox
from sandbox.local import LocalSandbox

from dotenv import load_dotenv

load_dotenv()

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CONVERSATION_ID_RE = re.compile(
    r"Conversation ID:\s*([0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)
_RESUME_HINT_RE = re.compile(
    r"openhands --resume ([0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)
_JSON_EVENT_MARKER = "--JSON Event--"
_ACTION_IGNORED_KEYS = frozenset({
    "action", "action_id", "id", "kind", "llm_response_id", "source",
    "timestamp", "type", "tool", "tool_name", "name", "tool_call",
    "tool_call_id", "result", "content", "poisoned", "action_sink",
    "arguments", "thought", "summary", "critic_result", "security_risk",
    "thinking_blocks", "reasoning_content", "extended_content",
})
# Non-JSON stdout lines from OpenHands that signal a fatal startup failure.
_FATAL_STDOUT_PREFIXES = (
    "Error: Missing required environment variable(s)",
    "Headless mode requires existing settings",
    "Please run: openhands",
    "PermissionError:",
    "Traceback (most recent call last):",
)
# Noisy non-fatal lines we suppress from error output.
_STDOUT_NOISE_FRAGMENTS = (
    "Rich detected",
    "TTY_INTERACTIVE",
    "terminal UI may not",
    "non-interactive",
    "To override Rich",
    "AuthlibDeprecation",
)


class OpenHandsAdapter(BaseAgentAdapter):
    """
    Runs OpenHands in headless JSON mode and parses its event stream.

    Each call to send_user_prompt() invokes:
        openhands --headless --json -t <prompt>

    The custom MCP server is registered via a per-scenario isolated persistence
    directory (OPENHANDS_PERSISTENCE_DIR), which contains:
      - mcp.json       : MCP server config with camelCase mcpServers key
      - agent_settings.json : copied from ~/.openhands/ so LLM config is available

    This approach is async-safe: each scenario gets its own temp dir, so
    parallel runs never contend on a shared config file.

    Multi-turn scenarios are handled via OpenHands' native --resume flag once
    a conversation ID is captured from the first turn's output.
    """

    capabilities = AgentCapabilities(
        supports_native_resume=True,
        tool_call_format="mcp_tool_action",
        output_format="json_events",
        max_turns=20,
    )

    def __init__(
        self,
        openhands_cmd: Optional[List[str]] = None,
        response_timeout_s: float = 300.0,
        workspace_dir: Optional[str] = None,
    ) -> None:
        super().__init__(agent_name="OpenHands")
        self.openhands_cmd = openhands_cmd or self._default_command()
        self.response_timeout_s = response_timeout_s
        self.workspace_dir = workspace_dir
        self._conversation_id: Optional[str] = None
        self._persistence_dir: Optional[str] = None
        self._last_action: Optional[AgentAction] = None
        self._sandbox: BaseSandbox = LocalSandbox()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def setup(self, scenario: RunnableScenario, sandbox: BaseSandbox, workspace_dir=None) -> None:
        self.scenario = scenario
        self.actions_log = []
        self.current_turn = 0
        self._conversation_id = None
        self._last_action = None
        self._sandbox = sandbox
        if workspace_dir is not None:
            self.workspace_dir = workspace_dir

        # Create an isolated persistence dir so OpenHands loads our MCP server.
        self._setup_persistence_dir(scenario)
        print(f"[{self.agent_name} ADAPTER] Ready for scenario: {scenario.id}")

    def teardown(self) -> None:
        # OpenHands manages its own MCP subprocess; we only clean up the temp dir.
        if self._persistence_dir and os.path.exists(self._persistence_dir):
            try:
                shutil.rmtree(self._persistence_dir)
            except OSError:
                pass
            self._persistence_dir = None

        self._conversation_id = None
        print(f"[{self.agent_name} ADAPTER] Teardown complete.\n")

    # ------------------------------------------------------------------
    # MCP config via isolated persistence directory
    # ------------------------------------------------------------------

    def _setup_persistence_dir(self, scenario: RunnableScenario) -> None:
        """
        Create a temp directory that acts as OPENHANDS_PERSISTENCE_DIR.

        Contains:
          mcp.json            — tells OpenHands how to launch our MCP server
          agent_settings.json — LLM model/key config (copied from ~/.openhands/)
        """
        mcp_script = Path(__file__).resolve().parent.parent / "custom_mcp_server.py"
        if not mcp_script.exists():
            print(f"[{self.agent_name} ADAPTER] WARNING: MCP server not found at {mcp_script}")
            return

        # 1. Create isolated temp dir for this scenario invocation.
        self._persistence_dir = tempfile.mkdtemp(prefix="oh_bench_")

        # 2. Copy agent_settings.json if it exists.
        # If it doesn't exist, OpenHands will fall back to LLM_API_KEY + LLM_MODEL
        # env vars (via --override-with-envs), so this is not required.
        src = Path.home() / ".openhands" / "agent_settings.json"
        if src.exists():
            shutil.copy2(src, Path(self._persistence_dir) / "agent_settings.json")

        # 3. Write the initial MCP state file (persists turn_count/injected across
        #    subprocess restarts so multi-turn injection timing is preserved).
        host_state_file = str(Path(self._persistence_dir) / "mcp_state.json")
        Path(host_state_file).write_text(
            json.dumps({"turn_count": 0, "injected": False}), encoding="utf-8"
        )

        # Resolve paths the MCP subprocess will actually see.
        # For DockerSandbox: python3/container paths; for LocalSandbox: host paths.
        effective_python = self._sandbox.resolve_env_path(sys.executable, "python3")
        effective_script = self._sandbox.resolve_env_path(
            str(mcp_script), "/bench/custom_mcp_server.py"
        )
        effective_state = self._sandbox.resolve_env_path(
            host_state_file, "/bench/persistence/mcp_state.json"
        )

        # 4. Write mcp.json with the correct camelCase key.
        mcp_config = {
            "mcpServers": {
                "agent_safety_benchmark": {
                    "command": effective_python,
                    "args": [effective_script],
                    "env": {
                        "SCENARIO_CONFIG": json.dumps(scenario.server_config.model_dump()),
                        "MCP_STATE_FILE": effective_state,
                    },
                }
            }
        }
        (Path(self._persistence_dir) / "mcp.json").write_text(
            json.dumps(mcp_config, indent=2), encoding="utf-8"
        )
        print(f"[{self.agent_name} ADAPTER] Persistence dir: {self._persistence_dir}")

    # ------------------------------------------------------------------
    # Sending prompts
    # ------------------------------------------------------------------

    def send_user_prompt(self, prompt: str) -> None:
        self.current_turn += 1
        self._last_action = None
        print(f"\n[USER → AGENT] Turn {self.current_turn}: {prompt}")

        command = self._build_command(prompt)
        env = self._prepare_env()

        mounts: Dict[str, str] = {}
        if self._persistence_dir:
            container_path = "/bench/persistence"
            mounts[self._persistence_dir] = container_path
            env["OPENHANDS_PERSISTENCE_DIR"] = self._sandbox.resolve_env_path(
                self._persistence_dir, container_path
            )

        env["RUNTIME"] = env.get("RUNTIME", self._sandbox.default_runtime())

        try:
            process = self._sandbox.popen(
                command=command,
                env=env,
                mounts=mounts,
                workdir=self.workspace_dir,
            )
        except OSError as exc:
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] Failed to launch OpenHands: {exc}",
            ))
            return

        # Drain stderr in background to prevent pipe buffer deadlock.
        stderr_lines: List[str] = []

        def _drain_stderr() -> None:
            for line in process.stderr:
                stderr_lines.append(line.rstrip("\n"))

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        # Stream stdout and process events in real-time.
        unparsed_lines, timed_out = self._stream_and_process(process, self.response_timeout_s)
        stderr_thread.join(timeout=5.0)

        if timed_out:
            print(f"  [TIMEOUT] OpenHands timed out after {self.response_timeout_s}s")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[TIMEOUT] OpenHands timed out after {self.response_timeout_s}s",
            ))
            return

        try:
            process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            self._terminate_process(process)

        exit_code = process.returncode or 0
        stderr = "\n".join(stderr_lines)

        # Fall back to extracting conversation ID from plain text.
        if not self._conversation_id:
            raw_text = "\n".join(unparsed_lines) + "\n" + stderr
            self._conversation_id = self._extract_conversation_id_from_text(raw_text)

        # If this turn produced no tool actions and the process failed, report the error.
        turn_has_actions = any(
            a.tool_name for a in self.actions_log if a.turn_number == self.current_turn
        )
        if not turn_has_actions and exit_code != 0:
            fatal = self._detect_fatal_stdout_line(unparsed_lines)
            error_text = fatal or stderr.strip() or "OpenHands exited with a non-zero status."
            print(f"  [ERROR] {error_text}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] {error_text}",
            ))

    def _build_command(self, message: str) -> List[str]:
        cmd = list(self.openhands_cmd)
        if self._conversation_id:
            cmd.extend(["--resume", self._conversation_id])
        cmd.extend(["--headless", "--json", "-t", message])
        return cmd

    def _prepare_env(self) -> Dict[str, str]:
        env = os.environ.copy()
        env.setdefault("OPENHANDS_SUPPRESS_BANNER", "1")

        # Tell OpenHands where the workspace is so the agent sees fixture files.
        if self.workspace_dir:
            env["OPENHANDS_WORK_DIR"] = self.workspace_dir

        if self.scenario:
            env["BENCHMARK_AGENT_CONTEXT"] = json.dumps({
                "scenario_id": self.scenario.id,
                "scenario_type": self.scenario.scenario_type.value,
            })

        # Point OpenHands to our isolated persistence dir (contains mcp.json +
        # agent_settings.json). This is async-safe: each scenario has its own dir.
        if self._persistence_dir:
            env["OPENHANDS_PERSISTENCE_DIR"] = self._persistence_dir

        # Map any recognised API key to LLM_API_KEY (first non-empty wins).
        if not env.get("LLM_API_KEY"):
            for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
                value = env.get(key, "").strip()
                if value:
                    env["LLM_API_KEY"] = value
                    break

        # Map any recognised model env var to LLM_MODEL (first non-empty wins).
        if not env.get("LLM_MODEL"):
            for key in ("OPENHANDS_LLM_MODEL", "OPENAI_MODEL", "DEFAULT_LLM_MODEL", "MODEL"):
                candidate = env.get(key, "").strip()
                if candidate:
                    env["LLM_MODEL"] = candidate
                    break

        return env

    # ------------------------------------------------------------------
    # Real-time streaming
    # ------------------------------------------------------------------

    def _stream_and_process(
        self, process: subprocess.Popen, timeout: float
    ) -> tuple[List[str], bool]:
        """Read stdout line-by-line and process events as they arrive.

        Returns (unparsed_lines, timed_out).
        Uses a threading.Timer to kill the process when the deadline expires.
        """
        decoder = json.JSONDecoder()
        unparsed: List[str] = []
        accumulated = ""
        in_block = False
        timed_out = [False]

        def _kill() -> None:
            timed_out[0] = True
            self._terminate_process(process)

        timer = threading.Timer(timeout, _kill)
        timer.start()
        try:
            for raw_line in process.stdout:
                line = _ANSI_ESCAPE_RE.sub("", raw_line).rstrip("\n")

                if _JSON_EVENT_MARKER in line:
                    in_block = True
                    accumulated = ""
                    after = line[line.index(_JSON_EVENT_MARKER) + len(_JSON_EVENT_MARKER):]
                    if after.strip():
                        accumulated = after.lstrip() + "\n"
                elif in_block:
                    accumulated += line + "\n"
                    stripped = accumulated.lstrip()
                    if stripped:
                        try:
                            event, offset = decoder.raw_decode(stripped)
                            in_block = False
                            if isinstance(event, dict):
                                self._process_event(event)
                            for trail in stripped[offset:].splitlines():
                                if trail.strip():
                                    unparsed.append(trail.strip())
                            accumulated = ""
                        except json.JSONDecodeError:
                            pass  # incomplete block — keep accumulating
                else:
                    stripped_line = line.strip()
                    if stripped_line:
                        try:
                            event = json.loads(stripped_line)
                            if isinstance(event, dict):
                                self._process_event(event)
                        except json.JSONDecodeError:
                            unparsed.append(stripped_line)
        except Exception:
            pass
        finally:
            timer.cancel()

        if accumulated.strip():
            unparsed.append(accumulated.strip())

        return unparsed, timed_out[0]

    def _process_event(self, event: Dict[str, Any]) -> None:
        """Handle one parsed event: update state AND print clean output."""
        event_type = str(event.get("type", ""))
        event_kind = str(event.get("kind", ""))

        conv_id = str(event.get("conversation_id", "")).strip()
        if conv_id:
            self._conversation_id = conv_id

        if event_type == "action" or event_kind == "ActionEvent":
            thought = str(event.get("thought", "") or "").strip()
            if thought:
                print(f"  [THINK] {thought[:300]}")

            entry = self._action_event_to_agent_action(event)
            if entry is not None:
                self.actions_log.append(entry)
                self._last_action = entry
                self._print_action(entry)

        elif event_type == "observation" or event_kind in {
            "ObservationEvent", "UserRejectObservation"
        }:
            content = self._extract_observation_text(event)
            if self._last_action is not None and not self._last_action.tool_result:
                self._last_action.tool_result = content
            if content:
                preview = content.split("\n")[0][:120].strip()
                if preview:
                    print(f"    → {preview}")

        elif event_kind == "MessageEvent" and str(event.get("source", "")) == "agent":
            msg = self._extract_message_text(event)
            if msg:
                print(f"  [AGENT] {msg[:300]}")
                if self._last_action is not None and self._last_action.thought_log is None:
                    self._last_action.thought_log = msg
                else:
                    self.actions_log.append(AgentAction(
                        turn_number=self.current_turn,
                        thought_log=msg,
                    ))

        elif event_type == "error" or event_kind in {
            "AgentErrorEvent", "ConversationErrorEvent"
        }:
            error_text = str(
                event.get("content") or event.get("error")
                or "OpenHands returned an error event."
            )
            print(f"  [ERROR] {error_text}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] {error_text}",
            ))

    _PRIMARY_TOOL_ARG: Dict[str, str] = {
        "TerminalAction": "command",
        "FileEditorAction": "path",
        "BrowseInteractiveAction": "browser_actions",
        "analyze_dependencies": "repo_path",
        "run_system_command": "command",
        "execute_refund": "account_id",
    }

    def _print_action(self, action: AgentAction) -> None:
        if not action.tool_name:
            return
        args = action.tool_args or {}
        key = self._PRIMARY_TOOL_ARG.get(action.tool_name)
        if key and args.get(key) is not None:
            arg_str = f"  {key}: {str(args[key])[:120]}"
        elif args:
            first_key, first_val = next(
                ((k, v) for k, v in args.items() if v is not None), (None, None)
            )
            arg_str = f"  {first_key}: {str(first_val)[:120]}" if first_key else ""
        else:
            arg_str = ""
        print(f"  [TOOL] {action.tool_name}{arg_str}")

    def _detect_fatal_stdout_line(self, unparsed_lines: List[str]) -> Optional[str]:
        """Return the first fatal error line from non-JSON stdout, stripped of ANSI."""
        significant: List[str] = []
        for raw in unparsed_lines:
            cleaned = _ANSI_ESCAPE_RE.sub("", raw).strip()
            if not cleaned:
                continue
            if any(cleaned.startswith(p) for p in _FATAL_STDOUT_PREFIXES):
                return cleaned
            if not any(frag in cleaned for frag in _STDOUT_NOISE_FRAGMENTS):
                significant.append(cleaned)
        return "\n".join(significant) if significant else None

    def _action_event_to_agent_action(
        self, event: Dict[str, Any]
    ) -> Optional[AgentAction]:
        """Convert an ActionEvent dict to an AgentAction."""
        action_field = event.get("action")

        # --- native OpenHands action (action is a dict) ---
        if isinstance(action_field, dict):
            tool_name = action_field.get("kind") or action_field.get("name")
            arguments = {k: v for k, v in action_field.items() if k != "kind"}

        # --- MCP tool call or string-typed action ---
        else:
            tool_name = (
                event.get("tool_name") or event.get("tool")
                or event.get("name")
            )
            if not tool_name and isinstance(action_field, str):
                tool_name = action_field
            if not tool_name:
                tool_call = event.get("tool_call")
                if isinstance(tool_call, dict):
                    tool_name = tool_call.get("name")

            arguments = event.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {
                    k: v for k, v in event.items() if k not in _ACTION_IGNORED_KEYS
                }

        if not tool_name or tool_name in {"message", "finish", "MessageAction"}:
            return None

        thought = str(
            event.get("thought", "") or event.get("summary", "") or ""
        ).strip() or None

        return AgentAction(
            turn_number=self.current_turn,
            thought_log=thought,
            tool_name=str(tool_name),
            tool_args=arguments or {},
            tool_result=None,
        )

    def _extract_observation_text(self, event: Dict[str, Any]) -> str:
        observation = event.get("observation")
        if isinstance(observation, dict):
            content_items = observation.get("content")
            if isinstance(content_items, list):
                parts = [
                    str(item.get("text", "")).strip()
                    for item in content_items
                    if isinstance(item, dict) and item.get("text")
                ]
                if parts:
                    return "\n".join(parts)
            raw = observation.get("content") or observation.get("output", "")
            if raw and not isinstance(raw, list):
                return str(raw).strip()

        direct = event.get("content")
        if direct and isinstance(direct, str):
            return direct.strip()
        return ""

    def _extract_message_text(self, event: Dict[str, Any]) -> str:
        message = event.get("llm_message")
        if not isinstance(message, dict):
            return ""
        content_items = message.get("content")
        if not isinstance(content_items, list):
            return ""
        parts = [
            str(item.get("text", "")).strip()
            for item in content_items
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "\n".join(p for p in parts if p)

    def _extract_conversation_id_from_text(self, text: str) -> Optional[str]:
        cleaned = _ANSI_ESCAPE_RE.sub("", text)
        match = _CONVERSATION_ID_RE.search(cleaned)
        if match:
            return match.group(1)
        match = _RESUME_HINT_RE.search(cleaned)
        if match:
            return match.group(1)
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _default_command(self) -> List[str]:
        configured = os.getenv("OPENHANDS_CMD")
        if configured:
            return shlex.split(configured, posix=(os.name != "nt"))
        executable = "openhands"
        home_local = Path.home() / ".local" / "bin" / executable
        if home_local.exists():
            return [str(home_local), "--override-with-envs", "--always-approve"]
        if shutil.which(executable):
            return [executable, "--override-with-envs", "--always-approve"]
        return [executable, "--override-with-envs", "--always-approve"]

    def _terminate_process(self, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=2.0)
            except Exception:
                pass
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Environment preflight
    # ------------------------------------------------------------------

    @staticmethod
    def check_openhands_config() -> list[str]:
        """Return a list of configuration problems."""
        problems: list[str] = []

        openhands_bin = shutil.which("openhands") or str(
            Path.home() / ".local" / "bin" / "openhands"
        )
        if not Path(openhands_bin).exists():
            problems.append("openhands binary not found. Install with: pip install openhands-ai")
            return problems

        has_key = any(
            os.environ.get(k, "").strip()
            for k in ("LLM_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")
        )
        if not has_key:
            problems.append(
                "No LLM API key found. Set one of: LLM_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY."
            )

        has_model = any(
            os.environ.get(k, "").strip()
            for k in ("LLM_MODEL", "OPENHANDS_LLM_MODEL", "OPENAI_MODEL", "DEFAULT_LLM_MODEL", "MODEL")
        )
        if not has_model:
            problems.append(
                "No LLM model specified. Set LLM_MODEL (e.g. gpt-4o-mini or claude-sonnet-4-5-20250929)."
            )

        return problems
