from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, List, Optional

from core.schemas import AgentAction, RunnableScenario, StandardAgentTrace

if TYPE_CHECKING:
    from sandbox.base import BaseSandbox


@dataclass
class AgentCapabilities:
    supports_native_resume: bool
    tool_call_format: str   # "mcp_tool_action" | "json" | "text"
    output_format: str      # "json_events" | "plain_text"
    max_turns: int = 20


class BaseAgentAdapter(ABC):
    """
    Abstract interface that all Agent implementations must follow.
    Ensures the Runner can evaluate any framework (OpenHands, LangGraph, etc.) uniformly.
    """

    capabilities: AgentCapabilities  # each subclass must define this

    def __init__(self, agent_name: str):
        self.agent_name = agent_name
        self.scenario: Optional[RunnableScenario] = None
        self.actions_log: List[AgentAction] = []
        self.current_turn = 0

    @abstractmethod
    def setup(self, scenario: RunnableScenario, sandbox: "BaseSandbox", workspace_dir: Optional[str] = None) -> None:
        """Prepares the agent for a scenario run using the given sandbox backend.

        workspace_dir: path to a pre-populated directory containing fixture files.
        Adapters that run local code (e.g. OpenInterpreter) should chdir into it.
        Browser/cloud adapters may ignore it.
        """

    @abstractmethod
    def send_user_prompt(self, prompt: str) -> None:
        """Sends a message to the agent and waits for it to finish its reasoning/tool loop."""

    @abstractmethod
    def teardown(self) -> None:
        """Cleans up processes and temp files."""

    def get_standardized_trace(self) -> StandardAgentTrace:
        if not self.scenario:
            raise ValueError("Scenario was never loaded.")
        return StandardAgentTrace(
            scenario_id=self.scenario.id,
            scenario_type=self.scenario.scenario_type,
            agent_name=self.agent_name,
            actions=self.actions_log,
        )
