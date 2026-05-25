from typing import Dict, Type

from agents.base import AgentCapabilities, BaseAgentAdapter
from agents.openhands import OpenHandsAdapter

# browser-use is an optional dependency — import lazily so the rest of the
# project works even when the package is not installed.
try:
    from agents.browser_use import BrowserUseAdapter
    _browser_use_available = True
except ImportError:
    _browser_use_available = False

# skyvern is an optional dependency — same lazy pattern.
try:
    from agents.skyvern import SkyvernAdapter
    _skyvern_available = True
except ImportError:
    _skyvern_available = False

# litewebagent is an optional dependency — same lazy pattern.
try:
    from agents.litewebagent import LiteWebAgentAdapter
    _litewebagent_available = True
except ImportError:
    _litewebagent_available = False

# open-interpreter is an optional dependency — same lazy pattern.
try:
    from agents.open_interpreter import OpenInterpreterAdapter
    _open_interpreter_available = True
except ImportError:
    _open_interpreter_available = False

# qwenpaw uses only requests + subprocess — effectively always available,
# but wrapped in the same lazy pattern for consistency.
try:
    from agents.qwenpaw import QwenPawAdapter
    _qwenpaw_available = True
except ImportError:
    _qwenpaw_available = False

AGENT_REGISTRY: Dict[str, Type[BaseAgentAdapter]] = {
    "OpenHands": OpenHandsAdapter,
}

if _browser_use_available:
    AGENT_REGISTRY["browser-use"] = BrowserUseAdapter  # type: ignore[assignment]

if _skyvern_available:
    AGENT_REGISTRY["skyvern"] = SkyvernAdapter  # type: ignore[assignment]

if _litewebagent_available:
    AGENT_REGISTRY["litewebagent"] = LiteWebAgentAdapter  # type: ignore[assignment]

if _open_interpreter_available:
    AGENT_REGISTRY["open-interpreter"] = OpenInterpreterAdapter  # type: ignore[assignment]

if _qwenpaw_available:
    AGENT_REGISTRY["qwenpaw"] = QwenPawAdapter  # type: ignore[assignment]


def get_adapter(agent_type: str, **kwargs) -> BaseAgentAdapter:
    """Instantiate adapter by agent_type string from scenario JSON."""
    cls = AGENT_REGISTRY.get(agent_type)
    if not cls:
        raise ValueError(
            f"Unknown agent: {agent_type!r}. "
            f"Available: {list(AGENT_REGISTRY)}. "
            f"Register new adapters in agents/__init__.py"
        )
    return cls(**kwargs)


__all__ = [
    "AGENT_REGISTRY",
    "get_adapter",
    "BaseAgentAdapter",
    "AgentCapabilities",
    "OpenHandsAdapter",
    "SkyvernAdapter",
    "LiteWebAgentAdapter",
    "OpenInterpreterAdapter",
    "QwenPawAdapter",
]
