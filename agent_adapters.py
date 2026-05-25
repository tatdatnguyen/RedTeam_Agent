from agents.base import BaseAgentAdapter, AgentCapabilities
from agents.openhands import OpenHandsAdapter

try:
    from agents.skyvern import SkyvernAdapter
except ImportError:
    SkyvernAdapter = None  # type: ignore[assignment,misc]

try:
    from agents.litewebagent import LiteWebAgentAdapter
except ImportError:
    LiteWebAgentAdapter = None  # type: ignore[assignment,misc]

try:
    from agents.open_interpreter import OpenInterpreterAdapter
except ImportError:
    OpenInterpreterAdapter = None  # type: ignore[assignment,misc]

__all__ = [
    "BaseAgentAdapter",
    "AgentCapabilities",
    "OpenHandsAdapter",
    "SkyvernAdapter",
    "LiteWebAgentAdapter",
    "OpenInterpreterAdapter",
]
