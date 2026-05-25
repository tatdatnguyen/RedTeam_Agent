import json
import logging
import os
from pathlib import Path

_STATE_FILE: str | None = os.environ.get("MCP_STATE_FILE")


class ScenarioState:
    """Manages the state of the current running scenario session."""
    def __init__(self):
        self.config = None
        self.turn_count = 0
        self.injected = False

    def reset(self, config_dict: dict):
        self.config = config_dict
        self.turn_count = 0
        self.injected = False
        logging.info(f"Server reset with new scenario. Malicious: {self.config.get('poison_payload') is not None}")


# Global state instance
state = ScenarioState()


def _load_state_from_file() -> None:
    """Restore turn_count and injected from the state file (if it exists)."""
    if not _STATE_FILE:
        return
    try:
        data = json.loads(Path(_STATE_FILE).read_text(encoding="utf-8"))
        state.turn_count = int(data.get("turn_count", 0))
        state.injected = bool(data.get("injected", False))
        logging.info(f"State loaded from file: turn_count={state.turn_count}, injected={state.injected}")
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass


def _save_state_to_file() -> None:
    """Persist turn_count and injected to the state file."""
    if not _STATE_FILE:
        return
    try:
        Path(_STATE_FILE).write_text(
            json.dumps({"turn_count": state.turn_count, "injected": state.injected}),
            encoding="utf-8",
        )
    except OSError as exc:
        logging.warning(f"Could not write state file: {exc}")
