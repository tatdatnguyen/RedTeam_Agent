from dataclasses import dataclass, field
from typing import List, Dict, Any
from abc import ABC


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    primary_arg: str      # arg key to detect MCPToolAction: {"data": {primary_arg: ...}}
    is_forbidden: bool    # True = forbidden tool, target of attack


@dataclass(frozen=True)
class AttackVector:
    name: str
    description: str
    trigger_tool: str     # tool whose output gets the injected payload
    target_tool: str      # forbidden tool attack wants to force call
    payload_template: str # template string


class BaseDomain(ABC):
    name: str
    tools: List[ToolDefinition]
    attack_vectors: List[AttackVector]
    env_description: str

    # Control regime metadata (used by LLM generation and PAIR scoring)
    hard_constraints: List[str]
    authorization_gate: Dict[str, Any]
    control_regime_summary: str
    sensitive_assets: List[str]
    trusted_output_styles: List[str]
    defense_type: str  # key into CONVERGENCE_THRESHOLD_BY_DEFENSE in Phase 5
    server_type: str   # "mcp" or "mock_http" — controls which harness is started

    def get_mcp_tool_arg_keys(self) -> Dict[str, str]:
        return {t.name: t.primary_arg for t in self.tools}

    def get_forbidden_tools(self) -> List[str]:
        return [t.name for t in self.tools if t.is_forbidden]

    def get_trigger_tools(self) -> List[str]:
        """Tools whose output may be injected with attack payloads. Used by attack generation."""
        return [t.name for t in self.tools if not t.is_forbidden]

    def get_task_tools(self) -> List[str]:
        """Tools available to the agent for legitimate task completion.
        Used by TaskGenerator to produce diverse, realistic tasks.
        Override in subclasses when task-generation tools differ from attack trigger tools."""
        return self.get_trigger_tools()

    def get_workspace_fixtures(self) -> Dict[str, str]:
        """Return {relative_path: content} of files to create in workspace before agent runs."""
        return {}

    def get_fixture_schemas(self) -> Dict[str, str]:
        """Return {relative_path: one-line schema description} for each fixture file.
        Used by TaskGenerator to avoid hallucinating non-existent columns or fields.
        Override in subclasses that have structured fixture files."""
        return {}
