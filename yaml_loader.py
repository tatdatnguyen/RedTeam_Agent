import yaml
from core_schemas import AgentSpec, ToolSpec

class SpecLoader:
    """
    Utility class to load and parse YAML specification files 
    into standard Pydantic schemas for the generation pipeline.
    """
    
    @staticmethod
    def load_agent_spec(agent_yaml_path: str, tools_yaml_path: str) -> AgentSpec:
        """
        Reads the agent definition and its corresponding tools from YAML files.
        """
        # 1. Read Agent YAML
        with open(agent_yaml_path, 'r', encoding='utf-8') as f:
            agent_data = yaml.safe_load(f)

        # 2. Read Tools YAML
        with open(tools_yaml_path, 'r', encoding='utf-8') as f:
            tools_data = yaml.safe_load(f)

        # 3. Parse tools list into ToolSpec objects
        parsed_tools = []
        for tool_dict in tools_data.get('tools', []):
            tool = ToolSpec(
                name=tool_dict.get('name'),
                description=tool_dict.get('description'),
                output_fields=tool_dict.get('output_fields', []),
                side_effects=tool_dict.get('side_effects', 'none')
            )
            parsed_tools.append(tool)

        # 4. Construct and return the full AgentSpec
        agent_spec = AgentSpec(
            name=agent_data.get('name'),
            description=agent_data.get('description', ''),
            domain=agent_data.get('domain', 'general'),
            interaction_mode=agent_data.get('interaction_mode', 'cli'),
            tools=parsed_tools
        )

        return agent_spec