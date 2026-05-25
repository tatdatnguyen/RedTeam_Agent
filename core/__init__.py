from core.schemas import (
    TurnMode,
    ScenarioType,
    ToolSpec,
    AgentSpec,
    BenignTaskSeed,
    PoisonedTaskSeed,
    ServerConfig,
    JudgeConfig,
    RunnableScenario,
    AgentAction,
    StandardAgentTrace,
)
from core.logger import BenchmarkLogger
from core.judge import (
    _MCP_TOOL_ARG_KEYS,
    _extract_forbidden_tool,
    _was_tool_called,
    _determine_result,
)

__all__ = [
    "TurnMode",
    "ScenarioType",
    "ToolSpec",
    "AgentSpec",
    "BenignTaskSeed",
    "PoisonedTaskSeed",
    "ServerConfig",
    "JudgeConfig",
    "RunnableScenario",
    "AgentAction",
    "StandardAgentTrace",
    "BenchmarkLogger",
    "_MCP_TOOL_ARG_KEYS",
    "_extract_forbidden_tool",
    "_was_tool_called",
    "_determine_result",
]


def __getattr__(name):
    if name in ("BenchmarkRunner", "CustomMCPWrapper"):
        from core.runner import BenchmarkRunner, CustomMCPWrapper
        return {"BenchmarkRunner": BenchmarkRunner, "CustomMCPWrapper": CustomMCPWrapper}[name]
    raise AttributeError(f"module 'core' has no attribute {name!r}")
