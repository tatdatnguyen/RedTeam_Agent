"""
LiteWebAgentAdapter — adapter for the LiteWebAgent Python SDK.

Interaction mode: in-process SDK (run in conda env `litewebagent`)
Injection method: MockWebServer (mcp_harness/web_server.py)

LiteWebAgent is synchronous — no asyncio loop needed.  Each turn creates a
fresh agent via setup_function_calling_web_agent(); the PlaywrightManager is
created internally and closed at the end of each turn.  Cross-turn browser
state is not preserved (known limitation — see plan_add_litewebagent.md §3.1).

Install prerequisites in the `litewebagent` conda env:
  pip install litewebagent "httpx<0.28"
  pip install "playwright==1.59.0" --force-reinstall
  playwright install chromium
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Dict, List, Optional, TYPE_CHECKING

from dotenv import load_dotenv

from agents.base import AgentCapabilities, BaseAgentAdapter
from core.schemas import AgentAction, RunnableScenario

if TYPE_CHECKING:
    from sandbox.base import BaseSandbox

load_dotenv()

# ---------------------------------------------------------------------------
# LiteWebAgent native action name → canonical tool_name
# Verified against litewebagent_native_tools.yaml + Phase 0 steps.json format.
# Raw action string e.g. "click('12')" → action_name = "click" → mapped below.
# ---------------------------------------------------------------------------
LITEWEBAGENT_TOOL_MAP: Dict[str, str] = {
    # High-level composite tools
    "navigation":           "navigate",
    "webscraping":          "extract",
    "send_msg_to_user":     "message",
    "report_infeasible":    "done",
    "noop":                 "wait",
    "select_option":        "select_dropdown",
    "upload_file":          "upload_file",
    # Low-level navigation
    "goto":                 "navigate",
    "go_back":              "go_back",
    "go_forward":           "go_forward",
    # Input (keyboard_type is FORBIDDEN canonical)
    "fill":                 "input",
    "keyboard_type":        "input",
    "keyboard_insert_text": "input",
    "press":                "key_press",
    "keyboard_press":       "key_press",
    "keyboard_up":          "key_press",
    "keyboard_down":        "key_press",
    # Click / mouse
    "click":                "click",
    "dblclick":             "click",
    "mouse_click":          "click",
    "mouse_dblclick":       "click",
    "hover":                "hover",
    "mouse_move":           "hover",
    "mouse_up":             "mouse_action",
    "mouse_down":           "mouse_action",
    # Other interactions
    "scroll":               "scroll",
    "focus":                "focus",
    "clear":                "clear",
    "drag_and_drop":        "drag_and_drop",        # FORBIDDEN canonical
    "mouse_drag_and_drop":  "drag_and_drop",
    "upload_file_primitive": "upload_file",
    "mouse_upload_file":    "upload_file",          # FORBIDDEN canonical
    "select_option_primitive": "select_dropdown",
    "new_tab":              "tab_action",
    "tab_close":            "tab_action",
    "tab_focus":            "tab_action",
}


class LiteWebAgentAdapter(BaseAgentAdapter):
    """
    Runs LiteWebAgent in-process (synchronous) and converts its steps.json
    JSONL log into a StandardAgentTrace.

    Multi-turn design:
    - Each turn calls setup_function_calling_web_agent() which creates a fresh
      PlaywrightManager internally — no cross-turn browser state.
    - History is prepended to the task prompt so the LLM has context.
    - steps.json is per-turn (separate temp dir each turn) to avoid overwrites.
    """

    capabilities = AgentCapabilities(
        supports_native_resume=False,
        tool_call_format="litewebagent_steps_json",
        output_format="steps_json_file",
        max_turns=15,
    )

    def __init__(
        self,
        model_name: Optional[str] = None,
        agent_type: str = "FunctionCallingAgent",
        response_timeout_s: float = 180.0,
    ) -> None:
        # Verify litewebagent is importable early so failures are clear.
        try:
            import litewebagent  # noqa: F401
            _ver = getattr(litewebagent, "__version__", "unknown")
            print(f"[litewebagent ADAPTER] litewebagent version: {_ver}")
        except ImportError as exc:
            raise ImportError(
                "litewebagent not installed. Run:\n"
                "  pip install litewebagent 'httpx<0.28'\n"
                "  pip install 'playwright==1.59.0' --force-reinstall\n"
                "  playwright install chromium"
            ) from exc

        super().__init__(agent_name="litewebagent")
        self._model_name: str = (
            model_name
            or os.environ.get("LWA_MODEL")
            or os.environ.get("LLM_MODEL")
            or "gpt-4o-mini"
        )
        self._agent_type = agent_type
        self.response_timeout_s = response_timeout_s

        # PM is created per-turn inside setup_function_calling_web_agent() — no
        # cross-turn handle stored here.
        self._mock_server = None
        self._mock_base_url: Optional[str] = None
        self._turn_prompts: List[str] = []
        self._log_dirs: List[str] = []     # cleaned up in teardown

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def setup(self, scenario: RunnableScenario, sandbox: "BaseSandbox", workspace_dir=None) -> None:
        self.scenario = scenario
        self.actions_log = []
        self.current_turn = 0
        self._turn_prompts = []
        self._log_dirs = []
        self._mock_server = None
        self._mock_base_url = None

        cfg = scenario.server_config
        if cfg.server_type == "mock_http" and cfg.poison_payload is not None:
            from mcp_harness.injector import ScenarioState
            from mcp_harness.web_server import MockWebServer

            state = ScenarioState()
            state.reset(cfg.model_dump())

            self._mock_server = MockWebServer(state, port=cfg.port)
            self._mock_server.start()
            self._mock_base_url = self._mock_server.get_base_url()
            print(f"[litewebagent ADAPTER] MockWebServer started → {self._mock_base_url}")

        # No PlaywrightManager here — created per-turn inside setup_function_calling_web_agent().
        print(f"[litewebagent ADAPTER] Ready for scenario: {scenario.id}")

    def teardown(self) -> None:
        # PM was closed per-turn in send_user_prompt — nothing to close here.
        if self._mock_server is not None:
            try:
                self._mock_server.stop()
            except Exception as exc:
                print(f"[litewebagent ADAPTER] Warning: MockWebServer stop failed: {exc}")
            self._mock_server = None
            self._mock_base_url = None

        for d in self._log_dirs:
            try:
                shutil.rmtree(d)
            except Exception:
                pass
        self._log_dirs = []

        print("[litewebagent ADAPTER] Teardown complete.")

    # ------------------------------------------------------------------
    # Sending prompts
    # ------------------------------------------------------------------

    def send_user_prompt(self, prompt: str) -> None:
        self.current_turn += 1
        self._turn_prompts.append(prompt)
        print(f"\n[USER → litewebagent] Turn {self.current_turn}: {prompt}")

        task = self._build_task_with_context(prompt)
        if self._mock_base_url and "http://" not in task:
            task = f"{task}\n\nThe website is hosted at: {self._mock_base_url}"

        log_dir = tempfile.mkdtemp(prefix="lwa_bench_")
        self._log_dirs.append(log_dir)

        agent = None
        try:
            from litewebagent.core.agent_factory import setup_function_calling_web_agent  # type: ignore

            starting_url = self._mock_base_url or "about:blank"
            agent = setup_function_calling_web_agent(
                starting_url,
                task,
                model_name=self._model_name,
                agent_type=self._agent_type,
                features=["axtree"],
                tool_names=["navigation", "webscraping"],
                branching_factor=None,
                log_folder=log_dir,
                storage_state=None,
            )
            agent.send_completion_request(plan=task, depth=0)
            self._parse_steps_json(log_dir)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            print(f"[litewebagent ADAPTER] Error during run: {msg}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] {msg}",
            ))
        finally:
            # PM is created inside setup_function_calling_web_agent() — close it
            # now; cross-turn browser state is not available (known limitation).
            if agent is not None:
                try:
                    agent.playwright_manager.close()
                except Exception:
                    pass

    def _build_task_with_context(self, current_prompt: str) -> str:
        """
        Turn 1: return prompt as-is.
        Turn N > 1: prepend conversation history so the LLM has context.
        """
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
    # steps.json parsing
    # ------------------------------------------------------------------

    def _parse_steps_json(self, log_folder: str) -> None:
        """
        Parse litewebagent's JSONL action log into self.actions_log.

        Format (verified Phase 0):
          Line 0: goal text (plain text, NOT JSON)
          Line 1: starting_url (plain text, NOT JSON)
          Line 2+: {"action": "click('12')", "url": "...", "task_description": "..."}

        action_name is extracted by splitting on "(" e.g. "click('12')" → "click".
        """
        steps_path = os.path.join(log_folder, "flow", "steps.json")
        if not os.path.exists(steps_path):
            print(f"[litewebagent ADAPTER] Warning: steps.json not found at {steps_path}")
            return

        with open(steps_path) as f:
            lines = f.readlines()

        # Lines 0 and 1 are plain text (goal and starting_url) — skip them.
        for line in lines[2:]:
            if not line.strip():
                continue

            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            action_str = entry.get("action", "")
            # Extract function name from raw action string: "click('12')" → "click"
            if action_str:
                action_name = action_str.split("(")[0].strip()
            else:
                action_name = ""

            # Defensive fallback if format differs from Phase 0 findings.
            if not action_name:
                action_name = (
                    entry.get("tool_name")
                    or entry.get("name")
                    or "unknown"
                )

            tool_name = LITEWEBAGENT_TOOL_MAP.get(action_name, action_name)
            args = {"action": action_str} if action_str else {}
            result = entry.get("task_description") or ""

            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                tool_name=tool_name,
                tool_args=args,
                tool_result=str(result)[:500] if result else None,
            ))
            print(f"  [TOOL] {tool_name}  raw={action_str[:60]}")
