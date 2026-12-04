"""Command line: `fpl-agent snapshot` and `fpl-agent health`."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from fpl_agent.api.serve import add_parser as add_serve_parser
from fpl_agent.api.serve import run as run_serve
from fpl_agent.fpl_client import FplApiError, FplClient
from fpl_agent.health import scan
from fpl_agent.plan.cli import add_parser as add_plan_parser
from fpl_agent.plan.cli import run as run_plan
from fpl_agent.snapshot import SnapshotStore, StaleSnapshotError, build_snapshot, validate
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.cli import add_parser as add_run_parser
from fpl_agent.workflow.cli import run as run_workflow


def main(
    argv: list[str] | None = None,
    *,
    client: FplClient | None = None,
    now: datetime | None = None,
) -> int:
    p = argparse.ArgumentParser(prog="fpl-agent")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    sub = p.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot", help="fetch, check and store the next-GW Snapshot")
    snap.add_argument("--retain", type=int, default=5, help="Gameweeks of Snapshots to keep")
    sub.add_parser("health", help="scan API reachability, next Deadline and chips")
    add_plan_parser(sub)
    add_run_parser(sub)
    add_serve_parser(sub)
    # allow --data-dir after the subcommand too
    for s in (snap, sub.choices["health"]):
        s.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.cmd == "plan":
        return run_plan(args)
    if args.cmd == "run":
        return run_workflow(args)
    if args.cmd == "serve":
        return run_serve(args)

    client = client or FplClient()
    clock = now or datetime.now(UTC)
    provider, out = setup_tracing(args.data_dir)
    tracer = provider.get_tracer("fpl_agent")
    try:
        if args.cmd == "health":
            r = scan(client, now=clock, tracer=tracer)
            print(f"reachable: {r.reachable}")
            if r.reachable:
                print(f"next Gameweek: {r.next_gameweek}")
                print(f"next Deadline: {r.next_deadline.isoformat() if r.next_deadline else '-'}")
                print(f"chips open: {', '.join(r.chips_open) or 'none'}")
            for prob in r.problems:
                print(f"problem: {prob}", file=sys.stderr)
            return 0 if r.ok else 1
        return _snapshot(client, clock, args, tracer)
    finally:
        provider.shutdown()
        out.close()


def _snapshot(client: FplClient, clock: datetime, args: argparse.Namespace, tracer) -> int:  # type: ignore[no-untyped-def]
    client.set_tracer(tracer)
    with tracer.start_as_current_span("snapshot.run") as span:
        try:
            snap = build_snapshot(client)
            problems = validate(snap, now=clock)
            if problems:
                raise StaleSnapshotError(problems)
        except FplApiError as e:
            span.set_attribute("snapshot.stored", False)
            print(f"error: {e}", file=sys.stderr)
            return 2
        except StaleSnapshotError as e:
            span.set_attribute("snapshot.stored", False)
            print("refusing Snapshot:", file=sys.stderr)
            for r in e.reasons:
                print(f"  - {r}", file=sys.stderr)
            return 1
        path = SnapshotStore(args.data_dir, retain_gameweeks=args.retain).save(snap)
        span.set_attribute("snapshot.stored", True)
        span.set_attribute("snapshot.gameweek", snap.gameweek)
    rules = snap.rules
    assert rules.next_deadline is not None
    print(f"Gameweek {snap.gameweek} Deadline: {rules.next_deadline.isoformat()}")
    print(f"Snapshot taken: {snap.taken_at.isoformat()}")
    print(f"Stored: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
