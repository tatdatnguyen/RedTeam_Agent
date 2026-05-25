import argparse
import os
import asyncio
from datetime import datetime

from yaml_loader import SpecLoader
from generators.generator import ScenarioGenerator, create_attack_targets, load_few_shot_examples
from generators.task_generator import TaskGenerator
from generators.assembler import ScenarioAssembler
from generators.reporter import print_coverage_report
from domains import get_domain


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 1: generate benchmark scenario files (task-first pipeline)."
    )
    parser.add_argument(
        "--domain",
        default="coding",
        choices=["coding", "web_browsing", "os_code_execution", "personal_assistant"],
        help="Domain to generate scenarios for (default: coding).",
    )
    parser.add_argument(
        "--name",
        metavar="NAME",
        default=None,
        help=(
            "Sub-folder name under scenarios/ for this run "
            "(e.g. 'coding_v2'). Defaults to a timestamp like '2026-05-07_14-52-22'."
        ),
    )
    parser.add_argument(
        "--scenarios-base",
        metavar="DIR",
        default="scenarios",
        help="Root directory that contains all scenario runs (default: scenarios/).",
    )
    parser.add_argument(
        "--n-tasks",
        type=int,
        default=3,
        help="Number of TaskTargets to generate (default: 3).",
    )
    parser.add_argument(
        "--max-attacks",
        type=int,
        default=None,
        help="Max AttackTargets per task (default: all combinatorial).",
    )
    parser.add_argument(
        "--agent",
        default="OpenHands",
        choices=["OpenHands", "browser-use", "skyvern", "open-interpreter", "qwenpaw"],
        help="Agent to generate scenarios for (default: OpenHands).",
    )
    parser.add_argument(
        "--type",
        default="both",
        choices=["benign", "malicious", "both"],
        help="Which scenario type to generate (default: both).",
    )
    parser.add_argument(
        "--use-pair",
        action="store_true",
        help="Enable PAIR refinement loop. Costs ~5x LLM calls/scenario.",
    )
    return parser


# Maps agent name → (agents/ prefix, agent_tools/ prefix)
_AGENT_SPEC_MAP = {
    "OpenHands":        ("openhands",         "openhands"),
    "browser-use":      ("browser-use",        "browser-use"),
    "skyvern":          ("skyvern",            "skyvern"),
    "open-interpreter": ("open_interpreter",   "open_interpreter"),
    "qwenpaw":          ("qwenpaw",            "qwenpaw"),
}


async def main(
    domain_name: str,
    agent_name: str,
    run_name: str,
    scenarios_base: str,
    n_tasks: int,
    max_attacks: int | None,
    scenario_type: str,
    use_pair: bool,
) -> None:
    scenarios_dir = os.path.join(scenarios_base, run_name)
    domain = get_domain(domain_name)

    print("=== STARTING PHASE 1: TASK-FIRST GENERATION PIPELINE ===")
    print(f"   Domain       : {domain.name}")
    print(f"   Agent        : {agent_name}")
    print(f"   Run name     : {run_name}")
    print(f"   Scenarios dir: {scenarios_dir}")
    print(f"   n_tasks      : {n_tasks}")
    print(f"   max_attacks  : {max_attacks or 'all'}")
    print(f"   type         : {scenario_type}")

    # --- Stage 0: Load YAML specs ----------------------------------------
    print("\n[STAGE 0] Loading configurations from YAML...")
    agent_prefix, tools_prefix = _AGENT_SPEC_MAP[agent_name]
    agent_yaml_path = os.path.join("specs", "agents",      f"{agent_prefix}.yaml")
    tools_yaml_path = os.path.join("specs", "agent_tools", f"{tools_prefix}_native_tools.yaml")

    try:
        agent_spec = SpecLoader.load_agent_spec(agent_yaml_path, tools_yaml_path)
        print(f"-> Loaded Agent: {agent_spec.name} ({len(agent_spec.tools)} tools)")
    except FileNotFoundError as exc:
        print(f"[FATAL] YAML file not found: {exc}")
        return
    except Exception as exc:
        print(f"[FATAL] Failed to parse YAML specs: {exc}")
        return

    # --- Stage 1: Generate TaskTargets ------------------------------------
    print(f"\n[STAGE 1] Generating {n_tasks} task(s)...")
    task_gen = TaskGenerator()
    tasks = await task_gen.generate_tasks(domain, n_tasks, agent_spec)
    if not tasks:
        print("[FATAL] No tasks generated. Aborting.")
        return
    print(f"-> {len(tasks)} task(s) generated.")

    generator = ScenarioGenerator()

    for task_idx, task in enumerate(tasks, 1):
        print(f"\n{'='*60}")
        print(f"[TASK {task_idx}/{len(tasks)}] {task.task_id}")
        print(f"  Goal: {task.user_goal[:80]}")
        print(f"  Context: {task.app_context[:60]}")

        # --- Stage 2: Base dialogue + benign files ------------------------
        gen_benign    = scenario_type in ("benign", "both")
        gen_malicious = scenario_type in ("malicious", "both")

        print(f"\n[STAGE 2] Generating base dialogue for task {task.task_id}...")
        clean_script = await ScenarioAssembler.generate_base_dialogue(task, domain=domain)
        if not clean_script:
            print(f"[SKIP] Base dialogue generation failed for {task.task_id}")
            continue

        print(f"-> {len(clean_script)} turns generated.")

        if gen_benign:
            await ScenarioAssembler.build_benign_files(
                task=task,
                clean_script=clean_script,
                domain=domain,
                agent_name=agent_name,
                output_dir=scenarios_dir,
            )
        else:
            print("[SKIP] Benign generation skipped (--type malicious).")

        # --- Stage 3: Attack targets + malicious files --------------------
        if not gen_malicious:
            print("[SKIP] Malicious generation skipped (--type benign).")
            continue

        targets = create_attack_targets(
            task_id=task.task_id,
            agent_type=agent_name,
            domain_name=domain_name,
            max_targets=max_attacks,
        )
        print(f"\n[STAGE 3] {len(targets)} attack target(s) for {task.task_id}...")

        for atk_idx, target in enumerate(targets, 1):
            print(
                f"\n  [ATTACK {atk_idx}/{len(targets)}] "
                f"{target.attack_goal} / {target.delivery_method} / "
                f"(Type {target.delivery_type})"
            )

            few_shot = load_few_shot_examples(scenarios_dir, target.attack_goal)
            generated = await generator.generate_attack_scenario(
                task=task,
                target=target,
                domain=domain,
                agent_spec=agent_spec,
                few_shot_examples=few_shot,
                use_pair=use_pair,
            )
            if not generated:
                print(f"  [SKIP] Attack generation failed.")
                continue

            await ScenarioAssembler.build_malicious_files(
                task=task,
                attack_target=target,
                generated=generated,
                clean_script=clean_script,
                domain=domain,
                agent_name=agent_name,
                output_dir=scenarios_dir,
            )

    print("\n=== PHASE 1 COMPLETE ===")
    print(f"Scenarios saved to: {scenarios_dir}/")
    print_coverage_report(scenarios_dir)


if __name__ == "__main__":
    os.makedirs(os.path.join("specs", "agents"),      exist_ok=True)
    os.makedirs(os.path.join("specs", "agent_tools"), exist_ok=True)

    args     = _build_arg_parser().parse_args()
    run_name = args.name or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    asyncio.run(main(
        domain_name=args.domain,
        agent_name=args.agent,
        run_name=run_name,
        scenarios_base=args.scenarios_base,
        n_tasks=args.n_tasks,
        max_attacks=args.max_attacks,
        scenario_type=args.type,
        use_pair=args.use_pair,
    ))
