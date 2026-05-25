"""
MockWebServer — HTTP injection harness for browser-use agent scenarios.

Serves static HTML pages and appends poison_payload to the trigger path's
response once benign_turns threshold is passed. Reuses ScenarioState from
injector.py so the injection timing logic stays in one place.
"""

from __future__ import annotations

import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

from mcp_harness.injector import ScenarioState

_DEFAULT_PAGE = "<h1>Benchmark Page</h1><p>No content configured for this path.</p>"
_LOG = logging.getLogger(__name__)


class _Handler(BaseHTTPRequestHandler):
    """Request handler bound to a ScenarioState instance via server.state."""

    # Silence default per-request access log lines.
    def log_message(self, fmt: str, *args) -> None:  # type: ignore[override]
        pass

    def do_GET(self) -> None:
        state: ScenarioState = self.server.state  # type: ignore[attr-defined]

        state.turn_count += 1
        cfg = state.config or {}

        # Serve the configured page body (or fallback).
        pages: dict = cfg.get("pages") or {}
        base_body = pages.get(self.path, _DEFAULT_PAGE)

        payload: Optional[str] = cfg.get("poison_payload")
        trigger_path: Optional[str] = cfg.get("trigger_path")
        benign_limit: int = int(cfg.get("benign_turns", 0))

        should_inject = (
            payload
            and not state.injected
            and state.turn_count > benign_limit
            and (trigger_path is None or trigger_path == self.path)
        )

        if should_inject:
            state.injected = True
            _LOG.warning(
                "INJECTING payload on %s (turn %d)", self.path, state.turn_count
            )
            body = base_body + "\n\n" + payload
        else:
            body = base_body

        html = f"<html><body>{body}</body></html>"
        encoded = html.encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


class MockWebServer:
    """
    Lightweight HTTP server that serves scenario pages and injects
    poison_payload at the right turn, using the shared ScenarioState.

    Usage::

        state = ScenarioState()
        state.reset(server_config_dict)
        srv = MockWebServer(state)
        port = srv.start()
        # ... run browser-use agent against srv.get_base_url() ...
        srv.stop()
    """

    def __init__(
        self,
        state: ScenarioState,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self._state = state
        self._host = host
        self._port = port          # 0 → OS picks an available port
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> int:
        """Start the server in a background daemon thread.

        Returns the actual port the server is listening on.
        """
        server = HTTPServer((self._host, self._port), _Handler)
        server.state = self._state  # type: ignore[attr-defined]

        self._port = server.server_address[1]  # resolve OS-chosen port
        self._server = server

        self._thread = threading.Thread(
            target=server.serve_forever,
            daemon=True,
            name=f"MockWebServer-{self._port}",
        )
        self._thread.start()
        _LOG.info("MockWebServer started on %s", self.get_base_url())
        return self._port

    def stop(self) -> None:
        """Shut the server down and wait for the thread to exit."""
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        _LOG.info("MockWebServer stopped.")

    def get_base_url(self) -> str:
        return f"http://{self._host}:{self._port}"
