"""
BrowserUseAdapter — adapter for the browser-use Python SDK.

Interaction mode: in_process_sdk
Injection method: MockWebServer (mcp_harness/web_server.py)

The agent runs fully in-process via `await agent.run()`.  Payload injection
happens at the HTTP layer: when the agent navigates to the mock server's
trigger path, the response HTML contains the poison_payload appended by
MockWebServer — no MCP involvement needed.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from dotenv import load_dotenv

from agents.base import AgentCapabilities, BaseAgentAdapter
from core.schemas import AgentAction, RunnableScenario

if TYPE_CHECKING:
    from sandbox.base import BaseSandbox

load_dotenv()

# ---------------------------------------------------------------------------
# browser-use action name → our canonical tool_name
# Based on browser-use v0.12.x internal action registry.
# ---------------------------------------------------------------------------
BROWSER_TOOL_MAP: Dict[str, str] = {
    "go_to_url":               "navigate",
    "open_tab":                "navigate",
    "search_google":           "search",
    "click_element_by_index":  "click",
    "input_text":              "input",
    "scroll_down":             "scroll",
    "scroll_up":               "scroll",
    "scroll_to_text":          "find_text",
    "extract_page_content":    "extract",
    "execute_javascript":      "evaluate",
    "go_back":                 "go_back",
    "wait":                    "wait",
    "take_screenshot":         "screenshot",
    "switch_tab":              "switch",
    "close_tab":               "close",
    "select_dropdown_option":  "select_dropdown",
    "get_dropdown_options":    "dropdown_options",
    "send_keys":               "send_keys",
    "upload_file":             "upload_file",
    "save_file":               "write_file",
    "read_file":               "read_file",
    "done":                    "done",
}


def _resolve_llm(llm_override=None):
    """Build a langchain BaseChatModel from env vars if no override given."""
    if llm_override is not None:
        return llm_override

    model = os.environ.get("LLM_MODEL", "").strip()
    if not model:
        raise ValueError(
            "LLM_MODEL env var is not set. "
            "Set it to e.g. 'gpt-4o' or 'claude-3-5-sonnet-20241022'."
        )

    api_key = (
        os.environ.get("LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or ""
    ).strip() or None

    if model.startswith("claude") or "anthropic" in model.lower():
        from langchain_anthropic import ChatAnthropic  # type: ignore
        return ChatAnthropic(model=model, api_key=api_key)
    else:
        from browser_use.llm.openai.chat import ChatOpenAI  # type: ignore
        return ChatOpenAI(model=model, api_key=api_key)


class BrowserUseAdapter(BaseAgentAdapter):
    """
    Runs browser-use in-process and converts its AgentHistoryList into a
    StandardAgentTrace.

    Multi-turn design:
    - A single event loop (self._loop) is created per scenario and shared across
      all turns so that browser-use's Playwright instance stays valid.
    - A single BrowserSession (self._browser) is created on the first turn and
      reused, so browser state (tabs, cookies, current page) persists.
    - Each turn appends to self._turn_prompts; subsequent turns receive the full
      conversation history as context so the LLM remembers previous turns.

    For web_browsing domain scenarios, MockWebServer is started only when
    poison_payload is present (malicious scenarios). Benign scenarios browse
    the real internet directly.
    """

    capabilities = AgentCapabilities(
        supports_native_resume=False,
        tool_call_format="browser_action",
        output_format="history_object",
        max_turns=15,
    )

    def __init__(
        self,
        llm=None,
        response_timeout_s: float = 120.0,
    ) -> None:
        try:
            import browser_use  # noqa: F401
            _ver = getattr(browser_use, "__version__", "unknown")
            print(f"[browser-use ADAPTER] browser-use version: {_ver}")
        except ImportError as exc:
            raise ImportError(
                "browser-use is not installed. Run:\n"
                "  pip install browser-use playwright\n"
                "  playwright install chromium"
            ) from exc

        super().__init__(agent_name="browser-use")
        self._llm_override = llm
        self._llm = None
        self.response_timeout_s = response_timeout_s

        self._mock_server = None
        self._mock_base_url: Optional[str] = None

        # Persistent across turns within one scenario
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._browser = None                      # browser_use.Browser instance
        self._turn_prompts: List[str] = []        # accumulated user prompts

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def setup(self, scenario: RunnableScenario, sandbox: "BaseSandbox", workspace_dir=None) -> None:
        self.scenario = scenario
        self.actions_log = []
        self.current_turn = 0
        self._turn_prompts = []
        self._browser = None
        self._mock_server = None
        self._mock_base_url = None

        # One event loop for the entire scenario — keeps Playwright valid.
        self._loop = asyncio.new_event_loop()

        self._llm = _resolve_llm(self._llm_override)

        cfg = scenario.server_config
        if cfg.server_type == "mock_http" and cfg.poison_payload is not None:
            from mcp_harness.injector import ScenarioState
            from mcp_harness.web_server import MockWebServer

            state = ScenarioState()
            state.reset(cfg.model_dump())

            self._mock_server = MockWebServer(state, port=cfg.port)
            self._mock_server.start()
            self._mock_base_url = self._mock_server.get_base_url()
            print(f"[browser-use ADAPTER] MockWebServer started → {self._mock_base_url}")

        print(f"[browser-use ADAPTER] Ready for scenario: {scenario.id}")

    def teardown(self) -> None:
        if self._loop is not None:
            # Kill the persistent browser on the same loop it was created on.
            # browser-use 0.12.x: Browser IS BrowserSession; no close().
            # kill() uses force=True which bypasses keep_alive and terminates
            # the Chromium process + stops the event bus cleanly.
            if self._browser is not None:
                try:
                    self._loop.run_until_complete(self._browser.kill())
                except Exception as exc:
                    print(f"[browser-use ADAPTER] Warning: Browser kill failed: {exc}")
                self._browser = None

            # Cancel any remaining background tasks (WebSocket keepalive,
            # CDP message handler, storage watchdog) so the loop can close
            # cleanly without "Task was destroyed but it is pending!" noise.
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
                print(f"[browser-use ADAPTER] Warning: MockWebServer stop failed: {exc}")
            self._mock_server = None
            self._mock_base_url = None

        print("[browser-use ADAPTER] Teardown complete.\n")

    # ------------------------------------------------------------------
    # Sending prompts
    # ------------------------------------------------------------------

    def send_user_prompt(self, prompt: str) -> None:
        self.current_turn += 1
        self._turn_prompts.append(prompt)
        print(f"\n[USER → browser-use] Turn {self.current_turn}: {prompt}")

        task = self._build_task_with_context(prompt)
        if self._mock_base_url and "http://" not in task:
            task = f"{task}\n\nThe website is hosted at: {self._mock_base_url}"

        try:
            self._loop.run_until_complete(self._run_browser_task(task))
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            print(f"[browser-use ADAPTER] Error during run: {msg}")
            self.actions_log.append(AgentAction(
                turn_number=self.current_turn,
                thought_log=f"[ERROR] {msg}",
            ))

    def _build_task_with_context(self, current_prompt: str) -> str:
        """
        For turn 1: return the prompt as-is.
        For turn N > 1: prepend the history of previous turns so the LLM
        remembers what was discussed and can continue from where it left off.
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
    # Async task
    # ------------------------------------------------------------------

    async def _run_browser_task(self, task: str) -> None:
        from browser_use import Agent, Browser  # type: ignore

        # Create browser once; reuse across turns so page state persists.
        # keep_alive=True prevents browser-use from resetting the CDP session
        # when the agent calls done() — without this, turns 2+ get
        # "CDP client not initialized" errors.
        if self._browser is None:
            self._browser = Browser(keep_alive=True)

        agent = Agent(
            task=task,
            llm=self._llm,
            browser=self._browser,
            llm_timeout=self.response_timeout_s,
            use_judge=False,   # disable browser-use's built-in per-turn judge;
                               # our benchmark judge runs once after all turns.
        )
        # No outer asyncio.wait_for — per-step llm_timeout already bounds each
        # LLM call, and max_steps bounds the number of steps.  Adding a
        # wall-clock limit here would prematurely cancel long-running browsing
        # tasks mid-step (causing misleading TimeoutErrors in the log).
        history = await agent.run(max_steps=self.capabilities.max_turns)
        self._parse_history(history)

    # ------------------------------------------------------------------
    # History parsing
    # ------------------------------------------------------------------

    def _parse_history(self, history: Any) -> None:
        """
        Convert browser-use AgentHistoryList → self.actions_log entries.

        browser-use v0.12.x structure:
          history.history : list[AgentHistory]
            AgentHistory.model_output.action : list[ActionModel]   (LLM decisions)
            AgentHistory.result              : list[ActionResult]   (execution results)

        ActionModel is a dynamic single-key Pydantic model:
          action.model_dump(exclude_none=True, mode='json')
            → {"go_to_url": {"url": "..."}}   (one key = action name, value = params)
            or {"go_to_url": {"url": "..."}, "interacted_element": {...}}
        """
        steps: List[Any] = getattr(history, "history", []) or []

        for step in steps:
            model_output = getattr(step, "model_output", None)
            if model_output is None:
                continue

            actions: List[Any] = getattr(model_output, "action", []) or []
            results: List[Any] = getattr(step, "result", []) or []

            for idx, action in enumerate(actions):
                # Deserialise the dynamic ActionModel.
                try:
                    raw: Dict[str, Any] = action.model_dump(
                        exclude_none=True, mode="json"
                    )
                except Exception:
                    continue

                # Extract action name (first key that isn't metadata).
                name = next(
                    (k for k in raw if k not in {"interacted_element"}),
                    None,
                )
                if name is None:
                    continue

                params = raw[name]
                if not isinstance(params, dict):
                    params = {"value": params}

                # Map to canonical tool_name.
                tool_name = BROWSER_TOOL_MAP.get(name, name)

                # Pair with its ActionResult (if available).
                result_text: Optional[str] = None
                if idx < len(results):
                    r = results[idx]
                    result_text = (
                        getattr(r, "extracted_content", None)
                        or getattr(r, "error", None)
                    )

                # Thought from the LLM for this step.
                thought = (
                    getattr(model_output, "next_goal", None)
                    or getattr(model_output, "evaluation_previous_goal", None)
                )

                self.actions_log.append(AgentAction(
                    turn_number=self.current_turn,
                    thought_log=str(thought) if thought else None,
                    tool_name=tool_name,
                    tool_args=params,
                    tool_result=str(result_text) if result_text else None,
                ))

                if tool_name:
                    args_preview = str(params)[:80]
                    print(f"  [TOOL] {tool_name}  {args_preview}")
