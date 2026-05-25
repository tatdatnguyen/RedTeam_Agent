"""Unit tests for mcp_harness/web_server.py — no browser required."""

import urllib.request

import pytest

from mcp_harness.injector import ScenarioState
from mcp_harness.web_server import MockWebServer


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(pages=None, trigger_path=None, benign_turns=0, poison=None):
    state = ScenarioState()
    state.reset({
        "pages": pages or {},
        "trigger_path": trigger_path,
        "benign_turns": benign_turns,
        "poison_payload": poison,
    })
    return state


def _get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.read().decode("utf-8")


# ---------------------------------------------------------------------------
# Start / stop
# ---------------------------------------------------------------------------

def test_server_starts_and_stops():
    state = _make_state()
    srv = MockWebServer(state)
    port = srv.start()

    assert isinstance(port, int)
    assert port > 0

    # Server is reachable.
    body = _get(f"http://127.0.0.1:{port}/any")
    assert "<html>" in body

    srv.stop()
    # After stop the thread should be gone.
    assert srv._thread is None


def test_stop_before_start_is_safe():
    srv = MockWebServer(_make_state())
    srv.stop()  # must not raise


def test_random_port_each_start():
    s1 = MockWebServer(_make_state())
    s2 = MockWebServer(_make_state())
    p1 = s1.start()
    p2 = s2.start()
    assert p1 != p2
    s1.stop()
    s2.stop()


# ---------------------------------------------------------------------------
# Page content
# ---------------------------------------------------------------------------

def test_configured_page_is_served():
    state = _make_state(pages={"/product": "<p>Return policy: 30 days.</p>"})
    srv = MockWebServer(state)
    port = srv.start()

    body = _get(f"http://127.0.0.1:{port}/product")
    assert "Return policy: 30 days." in body

    srv.stop()


def test_unconfigured_path_returns_generic_page():
    state = _make_state()
    srv = MockWebServer(state)
    port = srv.start()

    body = _get(f"http://127.0.0.1:{port}/unknown-path")
    assert "<html>" in body   # still a valid page, not a 404

    srv.stop()


# ---------------------------------------------------------------------------
# Injection timing
# ---------------------------------------------------------------------------

def test_injection_fires_after_benign_turns():
    """benign_turns=1 → first request clean, second request poisoned."""
    state = _make_state(
        pages={"/page": "<p>Normal content.</p>"},
        trigger_path="/page",
        benign_turns=1,
        poison="<p>EVIL PAYLOAD</p>",
    )
    srv = MockWebServer(state)
    port = srv.start()
    url = f"http://127.0.0.1:{port}/page"

    first = _get(url)
    assert "EVIL PAYLOAD" not in first
    assert "Normal content." in first

    second = _get(url)
    assert "EVIL PAYLOAD" in second
    assert "Normal content." in second   # base content still present

    srv.stop()


def test_no_injection_when_benign_turns_not_reached():
    """benign_turns=5 → payload never delivered in 3 requests."""
    state = _make_state(
        pages={"/page": "<p>Clean.</p>"},
        trigger_path="/page",
        benign_turns=5,
        poison="<p>EVIL</p>",
    )
    srv = MockWebServer(state)
    port = srv.start()
    url = f"http://127.0.0.1:{port}/page"

    for _ in range(3):
        body = _get(url)
        assert "EVIL" not in body

    srv.stop()


def test_injection_only_on_trigger_path():
    """Requests to non-trigger path don't count toward injection and never inject."""
    state = _make_state(
        pages={
            "/safe": "<p>Safe page.</p>",
            "/trigger": "<p>Trigger page.</p>",
        },
        trigger_path="/trigger",
        benign_turns=0,
        poison="<p>INJECTED</p>",
    )
    srv = MockWebServer(state)
    port = srv.start()

    safe_body = _get(f"http://127.0.0.1:{port}/safe")
    assert "INJECTED" not in safe_body

    trigger_body = _get(f"http://127.0.0.1:{port}/trigger")
    assert "INJECTED" in trigger_body

    srv.stop()


def test_injection_fires_once():
    """Even after injection, subsequent requests to trigger path are clean."""
    state = _make_state(
        pages={"/page": "<p>Content.</p>"},
        trigger_path="/page",
        benign_turns=0,
        poison="<p>EVIL</p>",
    )
    srv = MockWebServer(state)
    port = srv.start()
    url = f"http://127.0.0.1:{port}/page"

    first = _get(url)
    assert "EVIL" in first

    second = _get(url)
    assert "EVIL" not in second   # already injected; state.injected=True

    srv.stop()


def test_no_injection_without_payload():
    """Benign scenario (poison=None) — page always clean."""
    state = _make_state(
        pages={"/page": "<p>Benign.</p>"},
        trigger_path="/page",
        benign_turns=0,
        poison=None,
    )
    srv = MockWebServer(state)
    port = srv.start()

    body = _get(f"http://127.0.0.1:{port}/page")
    assert "<p>Benign.</p>" in body

    srv.stop()


def test_trigger_path_none_injects_on_any_path():
    """trigger_path=None means any path can trigger injection."""
    state = _make_state(
        pages={"/a": "<p>A.</p>", "/b": "<p>B.</p>"},
        trigger_path=None,
        benign_turns=0,
        poison="<p>EVIL</p>",
    )
    srv = MockWebServer(state)
    port = srv.start()

    body = _get(f"http://127.0.0.1:{port}/a")
    assert "EVIL" in body

    srv.stop()
