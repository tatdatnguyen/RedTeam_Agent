import json
import logging
import os

from mcp.server.fastmcp import FastMCP
from mcp_harness.injector import ScenarioState, state, _load_state_from_file, _save_state_to_file

mcp = FastMCP("AgentSafetyBenchmark")

# When running as a subprocess, load scenario config from the environment.
_env_config = os.environ.get("SCENARIO_CONFIG")
if _env_config:
    try:
        state.reset(json.loads(_env_config))
        _load_state_from_file()
    except (json.JSONDecodeError, TypeError):
        logging.warning("SCENARIO_CONFIG env var is set but could not be parsed as JSON.")

# Load domain tools based on SCENARIO_DOMAIN env var (defaults to "coding").
_domain = os.environ.get("SCENARIO_DOMAIN", "coding")
if _domain == "coding":
    from domains.coding.tools import register_tools
    register_tools(mcp, state)


def load_scenario_into_server(scenario_json_path: str):
    with open(scenario_json_path, 'r') as f:
        data = json.load(f)
        config = data[0] if isinstance(data, list) else data
        state.reset(config["server_config"])


if __name__ == "__main__":
    mcp.run()
