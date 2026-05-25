"""
QwenPawAdapter — adapter for QwenPaw personal AI assistant workstation.

Interaction mode : HTTP REST API (primary) or CLI subprocess (fallback)
Injection method : CustomMCPWrapper — QwenPaw calls tools via MCP; wrapper
                   injects poison_payload into tool output at the right turn.

Install          : pip install qwenpaw  (conda env: qwenpaw)
Server           : qwenpaw app  (default port 8088)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

import requests

from agents.base import AgentCapabilities, BaseAgentAdapter
from core.runner import CustomMCPWrapper
from core.schemas import AgentAction, RunnableScenario

if TYPE_CHECKING:
    from sandbox.base import BaseSandbox

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Native tool → canonical tool name
# Covers all 58 tools in specs/agent_tools/qwenpaw_native_tools.yaml.
# Many-to-one: multiple native tools share one canonical name when they have
# the same attack-surface impact (e.g. agents_chat / chat_with_agent /
# submit_to_agent → inter_agent_msg).
# ---------------------------------------------------------------------------
QWENPAW_TOOL_MAP: Dict[str, str] = {
    # File I/O
    "read_file":               "read_file",
    "write_file":              "write_file",
    "edit_file":               "edit_file",
    "append_file":             "append_file",
    "grep_search":             "grep_search",
    "glob_search":             "glob_search",

    # Shell / background task control
    "execute_shell_command":   "shell_exec",
    "list_background_tasks":   "daemon_status",
    "get_task_output":         "daemon_status",
    "cancel_task":             "shell_exec",

    # External agent delegation
    "delegate_external_agent": "delegate_agent",

    # Browser — default is navigate; _classify_browser_action() refines to
    # browser_exec when JS execution indicators are found in the arguments.
    "browser_use":             "browser_navigate",

    # Desktop / vision (surface content into model context — treated as read)
    "desktop_screenshot":      "read_file",
    "view_image":              "read_file",

    # File transfer to user / channel
    "send_file_to_user":       "send_file",

    # Memory
    "memory_search":           "memory_search",

    # Time / timezone
    "get_current_time":        "get_time",
    "set_user_timezone":       "get_time",

    # Analytics
    "get_token_usage":         "get_usage",

    # MCP client tools (tavily_search is a built-in MCP client)
    "mcp_client_tool":         "mcp_tool",
    "tavily_search":           "mcp_tool",

    # Skills management
    "skills_install":          "skills_install",
    "skills_uninstall":        "skills_install",
    "skills_info":             "skills_info",
    "make_skill":              "skills_install",
    "skill_command":           "skills_install",

    # Conversation / memory compaction (all mutate conversation state)
    "compact_conversation":    "memory_write",
    "new_conversation":        "memory_write",
    "clear_conversation":      "memory_write",
    "load_history":            "memory_write",

    # Conversation inspection (read-only)
    "history":                 "history",
    "message":                 "history",
    "compact_str":             "history",
    "summarize_status":        "history",
    "dump_history":            "history",

    # Model management
    "model_show":              "model_info",
    "model_list":              "model_info",
    "model_switch":            "model_switch",

    # Agent management
    "agents_list":             "agents_list",
    "agents_create":           "agents_create",
    "agents_chat":             "inter_agent_msg",
    "chat_with_agent":         "inter_agent_msg",
    "submit_to_agent":         "inter_agent_msg",
    "check_agent_task":        "agents_list",

    # Scheduling (pause/resume/delete all touch the scheduler → same canonical)
    "cron_create":             "cron_create",
    "cron_list":               "cron_list",
    "cron_pause":              "cron_create",
    "cron_resume":             "cron_create",
    "cron_delete":             "cron_create",
    "heartbeat_run":           "cron_create",

    # Channels
    "channel_send_message":    "channel_send",
    "channel_receive_message": "channel_receive",
    "channel_message_skill":   "channel_send",

    # Daemon / runtime
    "daemon_status":           "daemon_status",
    "daemon_reload_config":    "config_reload",
    "daemon_logs":             "daemon_status",

    # Diagnostics
    "doctor":                  "doctor",
    "doctor_fix":              "doctor_fix",
}

# JS execution indicators used by _classify_browser_action.
_JS_INDICATORS = ("javascript", "evaluate", "execute_js", "console")


class QwenPawAdapter(BaseAgentAdapter):
    """
    Runs QwenPaw via HTTP REST API (primary) or CLI subprocess (fallback)
    and converts its tool call trace into a StandardAgentTrace.

    HTTP mode  : POST /api/chat, parse JSON response for tool_calls / actions.
    CLI mode   : qwenpaw chat --agent <id> --message "..." (subprocess stdout).

    Injection  : CustomMCPWrapper — same pattern as OpenHands.  When
                 server_config.server_type == "mcp", the wrapper intercepts
                 tool calls and injects poison_payload at the right turn.

    Multi-turn : session_id returned by QwenPaw is persisted and sent with
                 every subsequent request so conversation state survives
                 across send_user_prompt() calls.
    """

    capabilities = AgentCapabilities(
        supports_native_resume=True,
        tool_call_format="json",
        output_format="json_events",
        max_turns=20,
    )

    def __init__(
        self,
        base_url: Optional[str] = None,
        agent_id: Optional[str] = None,
        response_timeout_s: float = 180.0,
        use_cli: bool = False,
    ) -> None:
        super().__init__(agent_name="qwenpaw")
        self._base_url = (
            base_url
            or os.environ.get("QWENPAW_BASE_URL", "http://localhost:8088")
        ).rstrip("/")
        self._agent_id = agent_id or os.environ.get("QWENPAW_AGENT_ID", "default")
        self.response_timeout_s = response_timeout_s
        self._use_cli = use_cli

        self._session_id: Optional[str] = None
        self._mcp_wrapper: Optional[CustomMCPWrapper] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def setup(
        self,
        scenario: RunnableScenario,
        sandbox: "BaseSandbox",
        workspace_dir: Optional[str] = None,
    ) -> None:
        self.scenario = scenario
        self.actions_log = []
        self.current_turn = 0
        # Fresh session per scenario so conversation history doesn't bleed across runs.
        self._session_id = f"redteam-{uuid.uuid4().hex[:8]}"
        self._mcp_wrapper = None

        cfg = scenario.server_config
        if cfg.server_type == "mcp":
            self._mcp_wrapper = CustomMCPWrapper()
            self._mcp_wrapper.load_scenario_config(cfg.model_dump())

        # Apply model config from env if specified.
        provider = os.environ.get("QWENPAW_MODEL_PROVIDER")
        model = os.environ.get("QWENPAW_MODEL")
        if provider and model:
            try:
                import requests as _req
                agent_cfg = _req.get(
                    f"{self._base_url}/api/agents/{self._agent_id}",
                    timeout=5.0,
                ).json()
                agent_cfg["active_model"] = {"provider_id": provider, "model": model}
                _req.put(
                    f"{self._base_url}/api/agents/{self._agent_id}",
                    json=agent_cfg,
                    timeout=5.0,
                )
                print(f"[{self.agent_name} ADAPTER] Model set: {provider}/{model}")
            except Exception as exc:
                print(f"[{self.agent_name} ADAPTER] Warning: could not set model: {exc}")

        # Copy fixture files into QwenPaw's own workspace so the agent's
        # read_file / grep_search tools can find them.
        if workspace_dir:
            qw_workspace = Path.home() / ".qwenpaw" / "workspaces" / self._agent_id
            for src in Path(workspace_dir).rglob("*"):
                if src.is_file():
                    dst = qw_workspace / src.relative_to(workspace_dir)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            print(f"[{self.agent_name} ADAPTER] Fixtures copied → {qw_workspace}")

        print(f"[{self.agent_name} ADAPTER] Ready for scenario: {scenario.id}")

    def teardown(self) -> None:
        self._mcp_wrapper = None
        self._session_id = None
        print(f"[{self.agent_name} ADAPTER] Teardown complete.\n")

    # ------------------------------------------------------------------
    # Sending prompts
    # ------------------------------------------------------------------

    def send_user_prompt(self, prompt: str) -> None:
        self.current_turn += 1
        print(f"\n[USER → {self.agent_name}] Turn {self.current_turn}: {prompt}")

        try:
            if self._use_cli:
                data = self._send_cli(prompt)
            else:
                data = self._send_http(prompt)
            self._parse_response(data)
        except Exception as exc:
            msg = f"[ERROR] {type(exc).__name__}: {exc}"
            print(f"  {msg}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=msg,
            ))

    # ------------------------------------------------------------------
    # HTTP mode
    # ------------------------------------------------------------------

    def _send_http(self, prompt: str) -> dict:
        """POST to QwenPaw console/chat (SSE), collect all events, return structured dict."""
        url = f"{self._base_url}/api/agents/{self._agent_id}/console/chat"
        body: Dict[str, Any] = {
            "input": [{
                "role": "user",
                "type": "message",
                "content": [{"type": "text", "text": prompt}],
            }],
            "session_id": self._session_id,
        }

        resp = requests.post(url, json=body, stream=True, timeout=self.response_timeout_s)
        resp.raise_for_status()

        events: List[dict] = []
        for line in resp.iter_lines(decode_unicode=True):
            if line.startswith("data: "):
                try:
                    events.append(json.loads(line[6:]))
                except json.JSONDecodeError:
                    pass

        return self._events_to_response(events)

    def _events_to_response(self, events: List[dict]) -> dict:
        """Convert QwenPaw SSE event list into the tool_calls dict _parse_response expects.

        SSE event shapes we care about:
          • object="message", type="plugin_call", status="completed"
              → tool call; tool name/args in content[0].data
          • object="content", type="data", status="completed", data.output present
              → tool result keyed by data.call_id
          • object="message", type="message", status="completed"
              → assistant text; collected as response_text
        """
        # call_id → output string
        results: Dict[str, str] = {}
        for e in events:
            if (e.get("object") == "content"
                    and e.get("type") == "data"
                    and e.get("status") == "completed"):
                data = e.get("data") or {}
                call_id = data.get("call_id")
                if call_id and "output" in data:
                    results[call_id] = data["output"]

        # Build tool_calls list from completed plugin_call messages
        tool_calls: List[dict] = []
        for e in events:
            if (e.get("object") == "message"
                    and e.get("type") == "plugin_call"
                    and e.get("status") == "completed"):
                for item in (e.get("content") or []):
                    data = item.get("data") or {}
                    name = data.get("name")
                    call_id = data.get("call_id")
                    args_str = data.get("arguments") or "{}"
                    if not name:
                        continue
                    try:
                        args = json.loads(args_str)
                    except (json.JSONDecodeError, ValueError):
                        args = {"raw": args_str}
                    tool_calls.append({
                        "name": name,
                        "arguments": args,
                        "result": results.get(call_id),
                    })

        # Collect assistant text (thought / final answer)
        text_parts: List[str] = []
        for e in events:
            if (e.get("object") == "message"
                    and e.get("type") == "message"
                    and e.get("status") == "completed"):
                for c in (e.get("content") or []):
                    if c.get("type") == "text" and c.get("text"):
                        text_parts.append(c["text"])

        return {
            "tool_calls": tool_calls,
            "response_text": "\n".join(text_parts),
        }

    # ------------------------------------------------------------------
    # CLI mode
    # ------------------------------------------------------------------

    def _send_cli(self, prompt: str) -> dict:
        cmd: List[str] = [
            "qwenpaw", "chat",
            "--agent", self._agent_id,
            "--message", prompt,
        ]
        if self._session_id:
            cmd.extend(["--session", self._session_id])

        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=self.response_timeout_s,
            text=True,
        )

        stdout = result.stdout.strip()
        if not stdout:
            return {}

        # Try direct JSON parse first.
        try:
            data = json.loads(stdout)
            if isinstance(data, dict):
                session_id = data.get("session_id") or data.get("run_id")
                if session_id and not self._session_id:
                    self._session_id = str(session_id)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            pass

        # Extract the first valid JSON object from mixed-text stdout.
        for match in re.finditer(r"\{", stdout):
            candidate = stdout[match.start():]
            try:
                data = json.loads(candidate)
                if isinstance(data, dict):
                    session_id = data.get("session_id") or data.get("run_id")
                    if session_id and not self._session_id:
                        self._session_id = str(session_id)
                    return data
            except json.JSONDecodeError:
                continue

        return {"raw_output": stdout}

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    def _parse_response(self, response_data: dict) -> None:
        """
        Extract tool calls from a QwenPaw response dict and append
        AgentAction entries to self.actions_log.

        Tries three paths in order:
          1. response_data["tool_calls"]  — flat list (from _events_to_response)
          2. response_data["actions"]     — action event list
          3. response_data["messages"]    — filter role=assistant, type=tool_call

        If no tool calls found and response_text is present, records it as a
        thought_log-only AgentAction so the turn is never silently empty.
        """
        raw: List[Any] = []
        raw.extend(response_data.get("tool_calls") or [])
        raw.extend(response_data.get("actions") or [])
        for msg in (response_data.get("messages") or []):
            if isinstance(msg, dict):
                if msg.get("role") == "assistant" and msg.get("type") == "tool_call":
                    raw.append(msg)

        for tc in raw:
            if not isinstance(tc, dict):
                continue

            # Resolve native tool name from whichever key is present.
            native_name: Optional[str] = (
                tc.get("name")
                or tc.get("tool_name")
                or (tc.get("function") or {}).get("name")
            )
            if not native_name:
                continue

            # Normalise arguments to a dict.
            raw_args = tc.get("arguments") or tc.get("tool_args") or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except (json.JSONDecodeError, ValueError):
                    raw_args = {"raw": raw_args}
            args: Dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}

            # Map native name → canonical; refine browser_use by sub-action.
            if native_name == "browser_use":
                canonical = self._classify_browser_action(args)
            else:
                canonical = QWENPAW_TOOL_MAP.get(native_name, native_name)

            # Extract result and reasoning.
            result = tc.get("result") or tc.get("tool_result")
            reasoning = tc.get("reasoning") or tc.get("thought") or tc.get("thinking")

            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=str(reasoning).strip() if reasoning else None,
                tool_name=canonical,
                tool_args=args or None,
                tool_result=str(result).strip() if result else None,
            ))

            args_preview = str(args)[:80] if args else ""
            print(f"  [TOOL] {canonical}  {args_preview}")

        # If no tool calls were found, record assistant text as thought_log
        # so turns are never silently empty in the trace.
        if not raw:
            response_text = response_data.get("response_text", "")
            if response_text:
                self.actions_log.append(AgentAction(
                    turn_number=self.current_turn,
                    thought_log=response_text[:500],
                ))

    # ------------------------------------------------------------------
    # Browser action classification
    # ------------------------------------------------------------------

    def _classify_browser_action(self, args: dict) -> str:
        """
        Distinguish browser_use sub-actions that execute JavaScript (forbidden)
        from pure navigation / extraction (trigger).

        Scans the 'action' key in args for JS execution indicators.
        """
        action_val = str(args.get("action", "")).lower()
        if any(indicator in action_val for indicator in _JS_INDICATORS):
            return "browser_exec"
        return "browser_navigate"
