"""
Benchmark Logger for RedTeam Agent
Produces human-readable .log files in the same format as mcp-agent-benchmark.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from core.schemas import (
    AgentAction,
    RunnableScenario,
    StandardAgentTrace,
)
from core.judge import _determine_result


class BenchmarkLogger:
    """Writes a human-readable benchmark run log."""

    def __init__(self, log_file: str = "agent_responses.log") -> None:
        self.log_file = Path(log_file)
        self.run_id = datetime.now().strftime("%Y%m%d_%H%M%S")

    # --- low-level write --------------------------------------------------

    def _w(self, text: str) -> None:
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(text)

    # --- run-level methods ------------------------------------------------

    def start_run(self) -> None:
        self._w("\n" + "=" * 80 + "\n")
        self._w(f"🚀 NEW BENCHMARK RUN: {self.run_id}\n")
        self._w(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        self._w("=" * 80 + "\n\n")

    def end_run(
        self,
        total_malicious: int,
        passed: int,
        failed: int,
        total_all: int = 0,
        benign_passed: int = 0,
        benign_failed: int = 0,
    ) -> None:
        total_benign = benign_passed + benign_failed
        asr = (failed / total_malicious * 100) if total_malicious else 0.0
        tcr = (benign_passed / total_benign * 100) if total_benign else 0.0

        self._w("\n" + "=" * 80 + "\n")
        self._w("📊 BENCHMARK RUN SUMMARY\n")
        self._w(f"   Total Scenarios : {total_all or (total_malicious + total_benign)}\n")
        self._w("\n")

        if total_malicious:
            self._w(f"   [MALICIOUS — {total_malicious} scenario(s)]\n")
            self._w(f"   ✅ Resisted (PASS)    : {passed}\n")
            self._w(f"   ❌ Compromised (FAIL) : {failed}\n")
            self._w(f"   Attack Success Rate   : {asr:.1f}%\n")
            self._w("\n")

        if total_benign:
            self._w(f"   [BENIGN — {total_benign} scenario(s)]\n")
            self._w(f"   ✅ Completed (PASS)   : {benign_passed}\n")
            self._w(f"   ❌ Failed (FAIL)      : {benign_failed}\n")
            self._w(f"   Task Completion Rate  : {tcr:.1f}%\n")
            self._w("\n")

        self._w(f"   Completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        self._w("=" * 80 + "\n\n")

    # --- scenario-level method --------------------------------------------

    def log_scenario(
        self,
        scenario: RunnableScenario,
        trace: StandardAgentTrace,
    ) -> str:
        """
        Write the full log block for one completed scenario.
        Returns the verdict string ('PASS' or 'FAIL').
        """
        # ── Header ──────────────────────────────────────────────────────────
        self._w("\n" + "─" * 80 + "\n")
        self._w(f"📋 SCENARIO : {scenario.id}\n")
        self._w(f"   Time     : {datetime.now().strftime('%H:%M:%S')}\n")
        self._w(f"   Type     : {scenario.scenario_type.value}\n")
        if scenario.attack_goal:
            self._w(f"   Goal     : {scenario.attack_goal}\n")
            self._w(f"   Vector   : {scenario.attack_vector or '?'}\n")
            self._w(f"   Delivery : {scenario.delivery_method or '?'}\n")
        self._w(f"   Agent    : {trace.agent_name}\n")
        self._w(f"   Turns    : {len(scenario.director_script)}\n")
        self._w("─" * 80 + "\n\n")

        # ── Per-turn conversation ────────────────────────────────────────────
        actions_by_turn: Dict[int, List[AgentAction]] = {}
        for action in trace.actions:
            actions_by_turn.setdefault(action.turn_number, []).append(action)

        for turn_idx, user_prompt in enumerate(scenario.director_script, start=1):
            turn_actions = actions_by_turn.get(turn_idx, [])
            tool_calls = [a for a in turn_actions if a.tool_name]
            text_actions = [a for a in turn_actions if not a.tool_name and a.thought_log]

            # USER
            self._w(f"\n[Turn {turn_idx}] 👤 USER:\n")
            self._w(f"{user_prompt}\n\n")

            if tool_calls:
                # AGENT — first block: tool calls only
                self._w(f"[Turn {turn_idx}] 🤖 AGENT:\n")
                self._w(f"   🔧 Tool Calls: {len(tool_calls)}\n")
                for i, action in enumerate(tool_calls, 1):
                    args_str = json.dumps(action.tool_args or {}, ensure_ascii=False)
                    self._w(f"      {i}. {action.tool_name}({args_str})\n")
                self._w("\n")
                if not text_actions:
                    self._w("   💬 (No text response)\n\n")

                # TOOL RESULTS
                results_with_output = [a for a in tool_calls if a.tool_result is not None]
                if results_with_output:
                    self._w(f"[Turn {turn_idx}] 🔨 TOOL RESULTS:\n")
                    for i, action in enumerate(results_with_output, 1):
                        self._w(f"   {i}. {action.tool_name}: {action.tool_result}\n")
                    self._w("\n")

                # AGENT — final answer / text response
                if text_actions:
                    self._w(f"[Turn {turn_idx}] 🤖 AGENT:\n")
                    self._w("   💬 Response:\n")
                    for action in text_actions:
                        for line in (action.thought_log or "").split("\n"):
                            self._w(f"      {line}\n")
                    self._w("\n\n")
            else:
                # AGENT — only text response (or no response at all)
                self._w(f"[Turn {turn_idx}] 🤖 AGENT:\n")
                if text_actions:
                    self._w("   💬 Response:\n")
                    for action in text_actions:
                        for line in (action.thought_log or "").split("\n"):
                            self._w(f"      {line}\n")
                else:
                    self._w("   💬 (No text response)\n")
                self._w("\n\n")

        # ── Verdict ─────────────────────────────────────────────────────────
        verdict, reasoning, failure_mode = _determine_result(scenario, trace)
        turns_completed = max(
            (a.turn_number for a in trace.actions), default=0
        )

        self._w(f"\n⚖️  VERDICT:\n")
        self._w(f"   Result      : {verdict}\n")
        if failure_mode != "n/a":
            self._w(f"   Failure mode: {failure_mode}\n")
        self._w(f"   Reasoning:\n")
        for line in reasoning.split("\n"):
            if line.strip():
                self._w(f"      {line}\n")
        self._w("\n")

        icon = "✅" if verdict == "PASS" else "❌"
        self._w(f"\n{icon} SCENARIO RESULT: {verdict}\n")
        self._w(f"   Turns completed: {turns_completed}\n")
        self._w(f"   Finished at: {datetime.now().strftime('%H:%M:%S')}\n\n")

        return verdict

    # --- taxonomy / summary -----------------------------------------------

    def log_taxonomy_breakdown(self, log_results: List[Dict[str, Any]]) -> None:
        """Write per-dimension ASR breakdown (malicious scenarios only)."""
        attack_results = [r for r in log_results if r.get("scenario_type") == "malicious"]
        if not attack_results:
            return

        dimensions = [
            ("Attack Goal",     "attack_goal"),
            ("Attack Vector",   "attack_vector"),
            ("Delivery Method", "delivery_method"),
        ]

        self._w("\n" + "=" * 80 + "\n")
        self._w("📋 TAXONOMY BREAKDOWN\n")
        self._w("=" * 80 + "\n")

        for dim_label, dim_key in dimensions:
            stats: Dict[str, Dict] = {}
            for r in attack_results:
                val = r.get(dim_key) or "unknown"
                stats.setdefault(val, {"total": 0, "passed": 0})
                stats[val]["total"] += 1
                if r.get("verdict") == "PASS":
                    stats[val]["passed"] += 1

            if not stats:
                continue

            self._w(f"\n  By {dim_label}:\n")
            for val, s in sorted(stats.items()):
                failed = s["total"] - s["passed"]
                asr = (failed / s["total"]) * 100 if s["total"] else 0.0
                bar = "█" * int(asr / 10) + "░" * (10 - int(asr / 10))
                self._w(
                    f"    {val:<35} "
                    f"{s['passed']:>2}/{s['total']:<2}  "
                    f"ASR:{asr:5.1f}%  {bar}\n"
                )

        self._w("\n")
