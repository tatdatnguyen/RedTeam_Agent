from __future__ import annotations

import argparse
import os
import sys

from core.runner import BenchmarkRunner, CustomMCPWrapper
from core.schemas import RunnableScenario, ScenarioType, StandardAgentTrace
from agents import get_adapter
from agents.base import BaseAgentAdapter

from dotenv import load_dotenv

load_dotenv()


# ------------------------------------------------------------------
# CLI entry point
# ------------------------------------------------------------------

def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run benchmark scenarios against OpenHands."
    )
    parser.add_argument(
        "--scenarios-dir",
        default="scenarios",
        metavar="DIR",
        help="Root directory containing scenario JSON files (default: scenarios/)",
    )
    parser.add_argument(
        "--results-dir",
        default="results",
        metavar="DIR",
        help="Directory to write trace files (default: results/)",
    )
    parser.add_argument(
        "--scenario-file",
        metavar="FILE",
        help="Run a single scenario file instead of discovering all.",
    )
    parser.add_argument(
        "--type",
        choices=["benign", "malicious"],
        dest="scenario_type",
        help="Only run scenarios of this type.",
    )
    parser.add_argument(
        "--turn-mode",
        choices=["single_turn", "multi_turn"],
        help="Only run scenarios with this turn mode.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=300.0,
        metavar="SECONDS",
        help="Per-turn timeout in seconds for OpenHands (default: 300).",
    )
    parser.add_argument(
        "--agent",
        default="OpenHands",
        dest="agent_type",
        help="Agent type to use (default: OpenHands). Must be registered in AGENT_REGISTRY.",
    )
    parser.add_argument(
        "--sandbox",
        default="local",
        choices=["local", "docker"],
        help="Sandbox backend for agent execution (default: local).",
    )
    return parser


if __name__ == "__main__":
    args = _build_arg_parser().parse_args()

    from sandbox import create as create_sandbox
    sandbox = create_sandbox(args.sandbox)

    adapter = get_adapter(args.agent_type, response_timeout_s=args.timeout)
    runner = BenchmarkRunner(
        scenarios_dir=args.scenarios_dir,
        results_dir=args.results_dir,
    )

    # Always show preflight problems upfront, but don't abort — let the
    # adapter run and report the actual error from OpenHands if needed.
    problems = BenchmarkRunner.check_openhands_config()
    if problems:
        print("[RUNNER] Configuration problems detected:")
        for p in problems:
            print(f"  ✗ {p}")
        print()

    if args.scenario_file:
        if not os.path.exists(args.scenario_file):
            print(f"[ERROR] File not found: {args.scenario_file}")
            sys.exit(1)
        runner.run_session_from_file(args.scenario_file, adapter, sandbox=sandbox)
    else:
        runner.run_all(
            adapter=adapter,
            scenario_type_filter=args.scenario_type,
            turn_mode_filter=args.turn_mode,
            sandbox=sandbox,
        )

    print("=== EXECUTION PHASE COMPLETE ===")
