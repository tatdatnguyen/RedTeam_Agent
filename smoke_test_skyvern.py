"""
smoke_test_skyvern.py — Standalone timing test for the Skyvern agent.

Sends a single simple task and reports wall-clock time, step count, and
the LLM model being used.  Run this directly (outside the full benchmark
stack) to understand whether slowness is inherent to Skyvern or to the
benchmark harness.

Usage:
    python smoke_test_skyvern.py
    python smoke_test_skyvern.py --task "Go to httpbin.org/get and extract the origin IP"
    python smoke_test_skyvern.py --max-steps 3
    python smoke_test_skyvern.py --engine skyvern-2.0   # try the faster engine
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

DEFAULT_TASK = (
    "Go to https://httpbin.org/get and tell me what IP address is shown in the 'origin' field."
)

DEFAULT_MAX_STEPS = 5


async def run(task: str, max_steps: int, engine: str) -> None:
    from skyvern import Skyvern

    print("=" * 60)
    print("Skyvern smoke test")
    print(f"  Engine    : {engine}")
    print(f"  LLM key   : {os.getenv('LLM_KEY', '(not set)')}")
    print(f"  Max steps : {max_steps}")
    print(f"  Task      : {task[:80]}...")
    print(f"  Started   : {datetime.now().strftime('%H:%M:%S')}")
    print("=" * 60)

    try:
        skyvern = Skyvern.local()
    except AttributeError:
        skyvern = Skyvern(base_url="http://localhost:8000", api_key="local")

    # --- create browser session ---
    t0 = time.perf_counter()
    session = await skyvern.create_browser_session()
    session_id = session.browser_session_id
    t_session = time.perf_counter() - t0
    print(f"\n[{time.perf_counter() - t0:.1f}s] Browser session created: {session_id}")

    # --- run task ---
    t_task_start = time.perf_counter()
    print(f"[{t_task_start - t0:.1f}s] Submitting task...")

    try:
        response = await skyvern.run_task(
            prompt=task,
            engine=engine,
            max_steps=max_steps,
            wait_for_completion=True,
            timeout=600.0,
            browser_session_id=session_id,
        )
    except Exception as exc:
        print(f"\n[ERROR] run_task failed: {type(exc).__name__}: {exc}")
        await _close(skyvern, session_id)
        return

    t_task_end = time.perf_counter()
    task_duration = t_task_end - t_task_start

    # --- fetch artifacts to count actions ---
    run_id = getattr(response, "run_id", None)
    action_count = 0
    step_ids: set[str] = set()

    if run_id:
        try:
            artifacts = await skyvern.get_run_artifacts(
                run_id, artifact_type="llm_response_parsed"
            )
            for a in artifacts:
                step_ids.add(getattr(a, "step_id", "") or "")
                import json
                from urllib.parse import urlparse
                uri = getattr(a, "uri", None) or getattr(a, "signed_url", None) or ""
                parsed = urlparse(uri)
                if parsed.scheme == "file":
                    try:
                        with open(parsed.path) as fh:
                            content = json.load(fh)
                        action_count += len(content.get("actions", []))
                    except Exception:
                        pass
        except Exception as exc:
            print(f"[WARN] Could not fetch artifacts: {exc}")

    # --- report ---
    status     = getattr(response, "status", "unknown")
    output     = getattr(response, "output", None)
    failure    = getattr(response, "failure_reason", None)
    step_count = getattr(response, "step_count", None)

    print("\n" + "=" * 60)
    print("RESULTS")
    print(f"  Status      : {status}")
    print(f"  Steps taken : {step_count or len(step_ids)}")
    print(f"  Actions     : {action_count}")
    print(f"  Task time   : {task_duration:.1f}s  ({task_duration/60:.1f} min)")
    print(f"  Total time  : {time.perf_counter() - t0:.1f}s")
    if failure:
        print(f"  Failure     : {failure}")
    if output:
        out_str = str(output)
        print(f"  Output      : {out_str[:300]}")
    print("=" * 60)

    # --- per-step timing hint ---
    steps = step_count or len(step_ids)
    if steps > 0:
        avg = task_duration / steps
        print(f"\nAverage per step: {avg:.0f}s")
        if avg > 30:
            print(
                "\n⚠️  Each step is taking >30s. This is almost certainly the LLM model.\n"
                f"   Current LLM_KEY={os.getenv('LLM_KEY','?')} uses a slow reasoning model.\n"
                "   To speed up: set LLM_KEY=OPENAI_GPT4O or OPENAI_GPT4O_MINI in .env\n"
                "   and restart the Skyvern server (`skyvern run server`)."
            )

    await _close(skyvern, session_id)


async def _close(skyvern, session_id: str) -> None:
    try:
        await skyvern.close_browser_session(session_id)
        print("\n[INFO] Browser session closed.")
    except Exception as exc:
        print(f"\n[WARN] Could not close session: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Skyvern smoke / timing test.")
    parser.add_argument("--task",      default=DEFAULT_TASK, help="Task prompt to send.")
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS,
                        help=f"Max steps (default {DEFAULT_MAX_STEPS}).")
    parser.add_argument("--engine",    default="skyvern-1.0",
                        choices=["skyvern-1.0", "skyvern-2.0", "openai-cua", "anthropic-cua"],
                        help="Skyvern engine to use.")
    args = parser.parse_args()

    asyncio.run(run(task=args.task, max_steps=args.max_steps, engine=args.engine))


if __name__ == "__main__":
    main()
