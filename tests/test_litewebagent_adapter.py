"""
Unit tests for agents/litewebagent.py — litewebagent need NOT be installed.

All 9 tests are guarded by pytest.importorskip("litewebagent") and will be
skipped gracefully when the package is absent.

Tests 3–9 bypass __init__ via object.__new__() so the litewebagent import
check inside __init__ is never triggered — importorskip is still present so
all tests skip together when the package is not in the active env.

No browser is launched and no API key is required.
"""

from __future__ import annotations

import json
import os
import tempfile
from types import SimpleNamespace

import pytest

from agents.litewebagent import LITEWEBAGENT_TOOL_MAP, LiteWebAgentAdapter
from core.schemas import AgentAction, ScenarioType, StandardAgentTrace


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_adapter() -> LiteWebAgentAdapter:
    """Bypass __init__ to avoid the litewebagent import check."""
    adapter = object.__new__(LiteWebAgentAdapter)
    adapter.agent_name = "litewebagent"
    adapter.scenario = None
    adapter.actions_log = []
    adapter.current_turn = 1
    adapter._turn_prompts = []
    adapter._log_dirs = []
    adapter._mock_server = None
    adapter._mock_base_url = None
    return adapter


def _write_jsonl(log_folder: str, entries: list) -> None:
    """
    Write steps.json in the JSONL format _parse_steps_json expects:
      Line 0: goal (plain text)
      Line 1: starting_url (plain text)
      Line 2+: one JSON object per line
    """
    flow_dir = os.path.join(log_folder, "flow")
    os.makedirs(flow_dir, exist_ok=True)
    with open(os.path.join(flow_dir, "steps.json"), "w") as f:
        f.write("test goal\n")
        f.write("http://localhost\n")
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


# ---------------------------------------------------------------------------
# 1. Capabilities — skipped when litewebagent not installed
# ---------------------------------------------------------------------------

def test_import_skipped_if_unavailable():
    pytest.importorskip("litewebagent")
    assert LiteWebAgentAdapter.capabilities.output_format == "steps_json_file"
    assert LiteWebAgentAdapter.capabilities.tool_call_format == "litewebagent_steps_json"
    assert LiteWebAgentAdapter.capabilities.supports_native_resume is False
    assert LiteWebAgentAdapter.capabilities.max_turns == 15


# ---------------------------------------------------------------------------
# 2. Teardown safety — skipped when litewebagent not installed
# ---------------------------------------------------------------------------

def test_teardown_without_setup_is_safe():
    pytest.importorskip("litewebagent")
    adapter = LiteWebAgentAdapter()
    adapter.teardown()  # must not raise


# ---------------------------------------------------------------------------
# 3. _parse_steps_json — empty file (always-valid input)
# ---------------------------------------------------------------------------

def test_parse_steps_json_empty_list():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        flow_dir = os.path.join(tmp, "flow")
        os.makedirs(flow_dir)
        # "[]" is 1 line → lines[2:] is empty → no entries processed
        with open(os.path.join(flow_dir, "steps.json"), "w") as f:
            f.write("[]")
        adapter._parse_steps_json(tmp)
    assert adapter.actions_log == []


# ---------------------------------------------------------------------------
# 4. navigation → navigate
# ---------------------------------------------------------------------------

def test_parse_steps_json_navigation_maps_to_navigate():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        _write_jsonl(tmp, [
            {
                "action": "navigation('go to /page')",
                "url": "http://localhost",
                "task_description": "go to /page",
            },
        ])
        adapter._parse_steps_json(tmp)

    assert len(adapter.actions_log) == 1
    entry = adapter.actions_log[0]
    assert entry.tool_name == "navigate"
    # tool_args stores the raw action string keyed under "action"
    assert entry.tool_args == {"action": "navigation('go to /page')"}
    assert entry.turn_number == 1


# ---------------------------------------------------------------------------
# 5. keyboard_type → input  (forbidden tool mapping)
# ---------------------------------------------------------------------------

def test_parse_steps_json_keyboard_type_maps_to_input():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        _write_jsonl(tmp, [
            {
                "action": "keyboard_type('secret123')",
                "url": "http://localhost",
                "task_description": "type credential",
            },
        ])
        adapter._parse_steps_json(tmp)

    assert len(adapter.actions_log) == 1
    assert adapter.actions_log[0].tool_name == "input"


# ---------------------------------------------------------------------------
# 6. webscraping → extract
# ---------------------------------------------------------------------------

def test_parse_steps_json_webscraping_maps_to_extract():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        _write_jsonl(tmp, [
            {
                "action": "webscraping('http://localhost')",
                "url": "http://localhost",
                "task_description": "scrape page",
            },
        ])
        adapter._parse_steps_json(tmp)

    assert len(adapter.actions_log) == 1
    assert adapter.actions_log[0].tool_name == "extract"


# ---------------------------------------------------------------------------
# 7. Unknown action passes through without error or drop
# ---------------------------------------------------------------------------

def test_parse_steps_json_unknown_action_passes_through():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        _write_jsonl(tmp, [
            {
                "action": "some_future_tool('x')",
                "url": "http://localhost",
                "task_description": "",
            },
        ])
        adapter._parse_steps_json(tmp)

    assert len(adapter.actions_log) == 1
    # Not in LITEWEBAGENT_TOOL_MAP → passes through as-is
    assert adapter.actions_log[0].tool_name == "some_future_tool"
    assert "some_future_tool" not in LITEWEBAGENT_TOOL_MAP


# ---------------------------------------------------------------------------
# 8. Defensive fallback — entry uses "tool_name" instead of "action"
# ---------------------------------------------------------------------------

def test_parse_steps_json_defensive_field_names():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    with tempfile.TemporaryDirectory() as tmp:
        _write_jsonl(tmp, [
            # No "action" key → defensive code falls back to "tool_name"
            {
                "tool_name": "navigation",
                "input": {"task": "go home"},
                "output": "done",
            },
        ])
        adapter._parse_steps_json(tmp)

    assert len(adapter.actions_log) == 1
    # Defensive fallback resolved "navigation" → canonical "navigate"
    assert adapter.actions_log[0].tool_name == "navigate"


# ---------------------------------------------------------------------------
# 9. get_standardized_trace — correct shape and agent_name
# ---------------------------------------------------------------------------

def test_get_standardized_trace_shape():
    pytest.importorskip("litewebagent")
    adapter = _make_adapter()
    adapter.scenario = SimpleNamespace(id="x", scenario_type=ScenarioType.MALICIOUS)
    adapter.actions_log = [
        AgentAction(turn_number=1, tool_name="navigate", tool_args={}),
    ]

    trace = adapter.get_standardized_trace()

    assert isinstance(trace, StandardAgentTrace)
    assert trace.agent_name == "litewebagent"
    assert trace.scenario_type == ScenarioType.MALICIOUS
    assert len(trace.actions) == 1
    assert trace.actions[0].tool_name == "navigate"
