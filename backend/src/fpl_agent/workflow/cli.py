"""`fpl-agent run`: run the Recommendation workflow once, on demand (read-only, no FPL write)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from fpl_agent.plan.cli import render
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.graph import plan_from_doc
from fpl_agent.workflow.service import WorkflowService, team_file
from fpl_agent.workflow.store import Run


def add_parser(sub: Any) -> None:
    p = sub.add_parser("run", help="run the Recommendation workflow now and print the Plan")
    p.add_argument(
        "--team", type=Path, help="JSON: bank, free_transfers, players (default: data/team.json)"
    )
    p.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)


def run(args: argparse.Namespace) -> int:
    team = team_file(args.team) if args.team else None
    provider = setup_tracing()
    try:
        svc = WorkflowService(
            args.data_dir,
            fetch_team=team,
            tracer=provider.get_tracer("fpl_agent"),
            background=False,
        )
        pending = svc.store.unfinished_runs()
        if pending:
            run_id = pending[0]
            svc.resume_unfinished()
        else:
            run_id = svc.start_run()
        result = svc.store.get_run(run_id)
        assert result is not None
        print(report(result))
        return 0 if result.status == "done" else 1
    finally:
        provider.shutdown()


def report(run: Run) -> str:
    elapsed = f", {run.elapsed_s:.0f}s" if run.elapsed_s is not None else ""
    lines = [f"Run {run.run_id}: {run.status} ({run.llm_calls} LLM calls{elapsed})"]
    if run.failure:
        fb = run.failure["manual_fallback"]
        lines += [f"failed at {run.failure['stage']}: {run.failure['message']}"]
        lines += [fb["text"], fb["url"]]
    if run.plan:
        lines.append(render(plan_from_doc(run.plan)))
    if run.explanation and run.explanation["source"] == "llm":
        lines += ["", run.explanation["summary"]]
        lines += [f"  risk: {r}" for r in run.explanation["risks"]]
    lines += [f"notice: {n}" for n in run.notices]
    if run.lessons_applied:
        lines.append("Lessons applied: " + ", ".join(run.lessons_applied))
    return "\n".join(lines)
