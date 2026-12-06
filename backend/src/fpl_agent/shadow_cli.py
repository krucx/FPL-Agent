"""Join a finished Gameweek's shadow signals to FPL's final player points."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplApiError, FplClient
from fpl_agent.shadow import ShadowLog, build_report, render_report

REPO_ROOT = Path(__file__).resolve().parents[3]


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("shadow-report", help="score a finished Gameweek's shadow signals")
    parser.add_argument("--gameweek", type=int, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)


def run(args: argparse.Namespace, *, client: FplClient | None = None) -> int:
    if args.gameweek < 1:
        print("error: Gameweek must be positive", file=sys.stderr)
        return 2
    client = client or FplClient()
    try:
        bootstrap = client.get("/bootstrap-static/").body
        event = next((row for row in bootstrap["events"] if row.get("id") == args.gameweek), None)
        if event is None or not event.get("finished"):
            print(f"error: Gameweek {args.gameweek} is not finished", file=sys.stderr)
            return 1
        live = client.get(f"/event/{args.gameweek}/live/").body
        fixtures = [
            fixture
            for fixture in client.get("/fixtures/").body
            if fixture.get("event") == args.gameweek
        ]
    except (FplApiError, KeyError, TypeError) as error:
        print(
            f"error: could not fetch final Gameweek points ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    actual = {
        int(row["id"]): int(row.get("stats", {}).get("total_points", 0))
        for row in live.get("elements", [])
    }
    report = build_report(
        ShadowLog(args.data_dir).read(),
        gameweek=args.gameweek,
        actual_points=actual,
        fixtures=fixtures,
    )
    output = args.output or REPO_ROOT / "docs" / "evals" / f"shadow-gw{args.gameweek:02d}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_report(report))
    print(f"Report: {output}")
    return 0
