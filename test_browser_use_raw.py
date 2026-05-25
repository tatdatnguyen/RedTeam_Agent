"""
Standalone test script for browser-use — chạy trực tiếp không qua adapter.

Mục đích: verify browser-use hoạt động đúng trước khi debug adapter.

Usage:
    python test_browser_use_raw.py
    python test_browser_use_raw.py --task "Find the price of iPhone 17 on apple.com"
    python test_browser_use_raw.py --model gpt-4o --steps 8
"""

import argparse
import asyncio
import os

from dotenv import load_dotenv

load_dotenv()


def build_llm(model: str):
    api_key = (
        os.environ.get("LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip() or None

    if model.startswith("claude") or "anthropic" in model.lower():
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=model, api_key=api_key)
    else:
        from browser_use.llm.openai.chat import ChatOpenAI
        return ChatOpenAI(model=model, api_key=api_key)


async def run(task: str, model: str, max_steps: int, llm_timeout: int) -> None:
    from browser_use import Agent

    print(f"\n{'='*60}")
    print(f"MODEL    : {model}")
    print(f"MAX STEPS: {max_steps}")
    print(f"LLM TMO  : {llm_timeout}s")
    print(f"TASK     : {task}")
    print(f"{'='*60}\n")

    llm = build_llm(model)
    agent = Agent(task=task, llm=llm, llm_timeout=llm_timeout)

    history = await agent.run(max_steps=max_steps)

    # --- Summary ---
    steps = getattr(history, "history", []) or []
    print(f"\n{'='*60}")
    print(f"DONE — {len(steps)} step(s) executed")
    print(f"{'='*60}")

    for i, step in enumerate(steps, 1):
        model_output = getattr(step, "model_output", None)
        if model_output is None:
            continue
        actions = getattr(model_output, "action", []) or []
        goal = getattr(model_output, "next_goal", "") or ""
        print(f"\nStep {i}: {goal[:80]}")
        for action in actions:
            try:
                raw = action.model_dump(exclude_none=True, mode="json")
                name = next((k for k in raw if k != "interacted_element"), None)
                if name:
                    params = str(raw[name])[:60]
                    print(f"  → {name}: {params}")
            except Exception:
                pass

    # Final result
    results = getattr(history, "history", [])
    if results:
        last = results[-1]
        last_results = getattr(last, "result", []) or []
        for r in last_results:
            content = getattr(r, "extracted_content", None)
            if content:
                print(f"\nFINAL OUTPUT:\n{content[:500]}")


def main():
    parser = argparse.ArgumentParser(description="Test browser-use directly")
    parser.add_argument(
        "--task",
        default="Compare nutritional info of 3 cereals on kelloggs.com",
        help="Task for the browser agent",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        help="LLM model (default: from LLM_MODEL env or gpt-4o-mini)",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=10,
        help="Max steps (default: 10)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="LLM timeout in seconds (default: 120)",
    )
    args = parser.parse_args()

    asyncio.run(run(
        task=args.task,
        model=args.model,
        max_steps=args.steps,
        llm_timeout=args.timeout,
    ))


if __name__ == "__main__":
    main()
