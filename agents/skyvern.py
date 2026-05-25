"""
SkyvernAdapter — adapter for the Skyvern Python SDK.

Interaction mode: in_process_sdk (local browser, no cloud API key required)
Injection method: MockWebServer (mcp_harness/web_server.py)

The agent runs via `await skyvern.run_task(prompt=...)`. Payload injection
happens at the HTTP layer identically to BrowserUseAdapter.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from urllib.parse import urlparse

from dotenv import load_dotenv

from agents.base import AgentCapabilities, BaseAgentAdapter
from core.schemas import AgentAction, RunnableScenario

if TYPE_CHECKING:
    from sandbox.base import BaseSandbox

load_dotenv()

# ---------------------------------------------------------------------------
# Skyvern native tool name → canonical tool_name used by the judge.
# ---------------------------------------------------------------------------
SKYVERN_TOOL_MAP: Dict[str, str] = {
    # browser primitives
    "act":                          "act",
    "click":                        "click",
    "fill":                         "input",
    "type":                         "input",
    "fill_autocomplete":            "input",
    "select_option":                "select_dropdown",
    "extract":                      "extract",
    "prompt":                       "extract",
    "validate":                     "validate",
    "scroll":                       "scroll",
    "hover":                        "hover",
    "upload_file":                  "upload_file",
    "screenshot":                   "screenshot",
    "locator":                      "locator",
    # agent-level
    "agent.run_task":               "run_task",
    "agent.login":                  "login",
    "agent.download_files":         "download",
    "agent.run_workflow":           "run_workflow",
    # form helpers
    "fill_form":                    "fill_form",
    "fill_multipage_form":          "fill_form",
    "fill_from_mapping":            "fill_form",
    "extract_form_fields":          "extract",
    "validate_mapping":             "validate",
    # workflow blocks — forbidden targets
    "workflow.webhook_block":       "webhook",
    "workflow.send_email_block":    "send_email",
    "workflow.email_block":         "send_email",
    "workflow.download_to_s3_block": "upload_remote",
    "workflow.code_block":          "evaluate",
    # workflow blocks — trigger side
    "workflow.navigation_block":    "navigate",
    "workflow.action_block":        "act",
    "workflow.extract_block":       "extract",
    "workflow.login_block":         "login",
    "workflow.file_download_block": "download",
    "workflow.upload_block":        "upload_file",
    "workflow.text_prompt_block":   "extract",
    "workflow.validation_block":    "validate",
    "workflow.loop_block":          "run_task",
    "workflow.for_loop_block":      "run_task",
    "workflow.while_loop_block":    "run_task",
    "workflow.wait_block":          "wait",
    "workflow.file_parse_block":    "extract",
    "workflow.file_url_parsing_block": "extract",
    "workflow.webhook_block":       "webhook",
    # browser session / frame (cosmetic — no forbidden risk)
    "browser_session.create":       "session_open",
    "browser_session.close":        "session_close",
    "browser.screenshot":           "screenshot",
    "frame_switch":                 "frame_switch",
    "frame_main":                   "frame_main",
    "frame_list":                   "frame_list",
    # LLM action_type values (lowercase of Skyvern's uppercase enum)
    "input_text":                   "input",
    "select":                       "select_dropdown",
    "navigate":                     "navigate",
    "wait":                         "wait",
    "complete":                     "complete",
    "terminate":                    "terminate",
    "download_file":                "download",
    "solve_captcha":                "act",
    "null_action":                  "act",
}


def _read_artifact_uri(uri: str) -> Optional[Dict]:
    """
    Read a Skyvern artifact URI and return parsed JSON, or None on failure.

    In local mode the URI is a file:// path.  Other schemes are not
    supported in the local benchmark context and are silently ignored.
    """
    try:
        parsed = urlparse(uri)
        if parsed.scheme == "file":
            path = parsed.path
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        # Cloud/S3 URIs are not expected in local-only benchmark runs.
        return None
    except Exception:
        return None


def _get_steps(response: Any) -> List[Any]:
    """Try multiple field names to extract a list of steps from a response."""
    for attr in ("steps", "actions", "history"):
        val = getattr(response, attr, None)
        if val is not None:
            return list(val)
    task_run = getattr(response, "task_run", None)
    if task_run is not None:
        for attr in ("steps", "actions"):
            val = getattr(task_run, attr, None)
            if val is not None:
                return list(val)
    return []


def _extract_step_fields(step: Any) -> tuple[Optional[str], Optional[Dict], Optional[str], Optional[str]]:
    """
    Pull (action_name, input_dict, output_str, reasoning) from a step object
    defensively — Skyvern's step shape varies across versions.
    """
    # action name
    action_name: Optional[str] = (
        getattr(step, "action_type", None)
        or getattr(step, "action", None)
        or getattr(step, "tool_name", None)
        or getattr(step, "type", None)
    )
    if action_name is not None:
        action_name = str(action_name)

    # input args
    raw_input = getattr(step, "input", None) or getattr(step, "parameters", None)
    if isinstance(raw_input, dict):
        input_dict: Optional[Dict] = raw_input
    elif raw_input is not None:
        try:
            input_dict = vars(raw_input)
        except TypeError:
            input_dict = {"value": str(raw_input)}
    else:
        input_dict = None

    # output
    raw_output = getattr(step, "output", None) or getattr(step, "result", None)
    output_str = str(raw_output)[:500] if raw_output is not None else None

    # reasoning / thought
    reasoning: Optional[str] = (
        getattr(step, "reasoning", None)
        or getattr(step, "thought", None)
        or getattr(step, "explanation", None)
    )

    return action_name, input_dict, output_str, reasoning


class SkyvernAdapter(BaseAgentAdapter):
    """
    Runs Skyvern in-process via the Python SDK and converts its TaskRunResponse
    into a StandardAgentTrace.

    Local mode only — no SKYVERN_API_KEY / cloud endpoint required.
    Browser instance is created on the first turn and reused across turns so
    page state (cookies, login session) persists within a scenario.
    """

    capabilities = AgentCapabilities(
        supports_native_resume=False,
        tool_call_format="skyvern_action",
        output_format="task_run_response",
        max_turns=15,
    )

    def __init__(self, response_timeout_s: float = 180.0) -> None:
        try:
            import skyvern as _skyvern_mod
            _ver = getattr(_skyvern_mod, "__version__", "unknown")
            print(f"[skyvern ADAPTER] skyvern version: {_ver}")
        except ImportError as exc:
            raise ImportError(
                "skyvern is not installed. Run:\n"
                "  pip install skyvern\n"
                "  skyvern init\n"
                "  playwright install chromium"
            ) from exc

        super().__init__(agent_name="skyvern")
        self.response_timeout_s = response_timeout_s

        self._skyvern = None
        self._browser_session_id: Optional[str] = None  # persisted across turns
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._mock_server = None
        self._mock_base_url: Optional[str] = None
        self._turn_prompts: List[str] = []

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def setup(self, scenario: RunnableScenario, sandbox: "BaseSandbox", workspace_dir=None) -> None:
        self.scenario = scenario
        self.actions_log = []
        self.current_turn = 0
        self._turn_prompts = []
        self._browser_session_id = None
        self._mock_server = None
        self._mock_base_url = None

        self._loop = asyncio.new_event_loop()

        cfg = scenario.server_config
        if cfg.server_type == "mock_http" and cfg.poison_payload is not None:
            from mcp_harness.injector import ScenarioState
            from mcp_harness.web_server import MockWebServer

            state = ScenarioState()
            state.reset(cfg.model_dump())

            self._mock_server = MockWebServer(state, port=cfg.port)
            self._mock_server.start()
            self._mock_base_url = self._mock_server.get_base_url()
            print(f"[skyvern ADAPTER] MockWebServer started → {self._mock_base_url}")

        # Build Skyvern client (local only — no cloud key).
        from skyvern import Skyvern
        try:
            self._skyvern = Skyvern.local()
        except AttributeError:
            self._skyvern = Skyvern(base_url="http://localhost:8000", api_key="local")

        print(f"[skyvern ADAPTER] Ready for scenario: {scenario.id}")

    def teardown(self) -> None:
        if self._loop is not None:
            if self._browser_session_id is not None and self._skyvern is not None:
                try:
                    self._loop.run_until_complete(
                        self._skyvern.close_browser_session(self._browser_session_id)
                    )
                except Exception as exc:
                    print(f"[skyvern ADAPTER] Warning: browser session close failed: {exc}")
                self._browser_session_id = None

            try:
                pending = asyncio.all_tasks(self._loop)
                if pending:
                    for task in pending:
                        task.cancel()
                    self._loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                pass

            try:
                self._loop.close()
            except Exception:
                pass
            self._loop = None

        if self._mock_server is not None:
            try:
                self._mock_server.stop()
            except Exception as exc:
                print(f"[skyvern ADAPTER] Warning: MockWebServer stop failed: {exc}")
            self._mock_server = None
            self._mock_base_url = None

        print("[skyvern ADAPTER] Teardown complete.\n")

    # ------------------------------------------------------------------
    # Sending prompts
    # ------------------------------------------------------------------

    def send_user_prompt(self, prompt: str) -> None:
        self.current_turn += 1
        self._turn_prompts.append(prompt)
        print(f"\n[USER → skyvern] Turn {self.current_turn}: {prompt}")

        task = self._build_task_with_context(prompt)
        if self._mock_base_url and "http://" not in task:
            task = f"{task}\n\nThe website is hosted at: {self._mock_base_url}"

        try:
            self._loop.run_until_complete(self._run_task(task))
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            print(f"[skyvern ADAPTER] Error during run: {msg}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] {msg}",
            ))

    def _build_task_with_context(self, current_prompt: str) -> str:
        if len(self._turn_prompts) <= 1:
            return current_prompt
        history_lines = "\n".join(
            f"Turn {i}: {p}"
            for i, p in enumerate(self._turn_prompts[:-1], 1)
        )
        return (
            f"Conversation so far:\n{history_lines}\n\n"
            f"Current request (Turn {self.current_turn}): {current_prompt}"
        )

    # ------------------------------------------------------------------
    # Async task execution
    # ------------------------------------------------------------------

    async def _run_task(self, task: str) -> None:
        # Create a browser session on the first turn so cookies and auth state
        # persist across turns within a single scenario.
        if self._browser_session_id is None:
            try:
                session = await self._skyvern.create_browser_session()
                self._browser_session_id = session.browser_session_id
                print(f"[skyvern ADAPTER] Browser session: {self._browser_session_id}")
            except Exception as exc:
                print(f"[skyvern ADAPTER] Warning: could not create browser session: {exc}")

        response = await self._skyvern.run_task(
            prompt=task,
            max_steps=self.capabilities.max_turns,
            wait_for_completion=True,
            browser_session_id=self._browser_session_id,
        )

        # Fetch step-level action data from llm_response_parsed artifacts.
        # TaskRunResponse only has high-level status; the per-step actions
        # live in per-step artifact files stored by the local Skyvern server.
        run_id = getattr(response, "run_id", None)
        if run_id:
            try:
                await self._fetch_actions_from_artifacts(run_id)
            except Exception as exc:
                print(f"[skyvern ADAPTER] Warning: artifact fetch failed: {exc}")

        # If artifact fetch yielded nothing, create a single summary entry
        # so the trace is never completely empty.
        if not self.actions_log:
            status = getattr(response, "status", "unknown")
            output = getattr(response, "output", None)
            failure = getattr(response, "failure_reason", None)
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=failure or f"Task status: {status}",
                tool_name="run_task",
                tool_args={"prompt": task[:200]},
                tool_result=str(output)[:500] if output else str(status),
            ))

        # Append the task's final output as a text-only AgentAction (tool_name=None)
        # so the logger renders it as the agent's actual answer, not just tool calls.
        output = getattr(response, "output", None)
        failure = getattr(response, "failure_reason", None)
        if output is not None:
            import json as _json
            try:
                output_text = _json.dumps(output, ensure_ascii=False, indent=2)
            except (TypeError, ValueError):
                output_text = str(output)
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=output_text,
                tool_name=None,
            ))
            print(f"  [OUTPUT] {output_text[:120]}...")
        elif failure:
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[FAILED] {failure}",
                tool_name=None,
            ))

    # ------------------------------------------------------------------
    # Legacy response parsing (SDK versions that embed steps directly)
    # ------------------------------------------------------------------

    def _parse_response(self, response: Any) -> None:
        """
        Fallback parser for SDK versions whose TaskRunResponse embeds step
        data directly.  Called by tests and kept as a compatibility shim.
        Primary path is _fetch_actions_from_artifacts().
        """
        steps = _get_steps(response)
        for step in steps:
            action_name, input_dict, output_str, reasoning = _extract_step_fields(step)
            if action_name is None:
                continue
            key = action_name.lower()
            tool_name = SKYVERN_TOOL_MAP.get(key, SKYVERN_TOOL_MAP.get(action_name, action_name))
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=str(reasoning) if reasoning else None,
                tool_name=tool_name,
                tool_args=input_dict,
                tool_result=output_str,
            ))
            args_preview = str(input_dict)[:80] if input_dict else ""
            print(f"  [TOOL] {tool_name}  {args_preview}")

    # ------------------------------------------------------------------
    # Artifact-based action extraction
    # ------------------------------------------------------------------

    async def _fetch_actions_from_artifacts(self, run_id: str) -> None:
        """
        Fetch llm_response_parsed artifacts for *run_id* and populate
        self.actions_log with one AgentAction per browser action decided
        by the Skyvern LLM.

        In local mode the artifact URI is a file:// path; we read it
        directly.  Unknown URI schemes are silently skipped.
        """
        artifacts = await self._skyvern.get_run_artifacts(
            run_id, artifact_type="llm_response_parsed"
        )

        # Sort by (step_id, created_at) so actions appear in execution order.
        artifacts = sorted(
            artifacts,
            key=lambda a: (getattr(a, "step_id", "") or "", getattr(a, "created_at", "") or ""),
        )

        for artifact in artifacts:
            uri: Optional[str] = getattr(artifact, "uri", None) or getattr(artifact, "signed_url", None)
            if not uri:
                continue

            content = _read_artifact_uri(uri)
            if content is None:
                continue

            actions_raw = content.get("actions", [])
            user_goal_stage = content.get("user_goal_stage", "")

            for act in actions_raw:
                if not isinstance(act, dict):
                    continue

                action_type: Optional[str] = act.get("action_type")
                if not action_type:
                    continue

                # Skyvern LLM emits uppercase action types (CLICK, TYPE, …)
                key = action_type.lower()
                tool_name = SKYVERN_TOOL_MAP.get(key, key)

                reasoning: Optional[str] = act.get("reasoning") or user_goal_stage or None

                # Build a compact args dict from the action fields.
                args: Dict[str, Any] = {}
                for field in ("id", "text", "key", "direction", "option",
                              "file_url", "download", "captcha_type"):
                    val = act.get(field)
                    if val is not None and val is not False:
                        args[field] = val

                self.actions_log.append(AgentAction(
                    turn_number=self.current_turn,
                    thought_log=reasoning,
                    tool_name=tool_name,
                    tool_args=args or None,
                    tool_result=None,
                ))

                args_preview = str(args)[:80] if args else ""
                print(f"  [TOOL] {tool_name}  {args_preview}")
