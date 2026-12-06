"""`fpl-agent plan`: print the deterministic Plan for the latest stored Snapshot (read-only)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from fpl_agent.plan.model import LocksClashError, OwnedPlayer, Plan, PlanRules, Team
from fpl_agent.plan.optimiser import make_plan
from fpl_agent.snapshot import SnapshotStore


def add_parser(sub: Any) -> None:
    p = sub.add_parser("plan", help="print the Plan for the latest stored Snapshot")
    p.add_argument("--team", type=Path, required=True, help="JSON: bank, free_transfers, players")
    p.add_argument("--horizon", type=int, default=PlanRules.horizon)
    p.add_argument("--hit-margin", type=float, default=PlanRules.hit_margin)
    p.add_argument("--max-hits", type=int, default=PlanRules.max_hits)
    p.add_argument("--lock", type=int, action="append", default=[], help="player id")
    p.add_argument("--ban", type=int, action="append", default=[], help="player id")
    p.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)


def load_team(path: Path) -> Team:
    doc = json.loads(path.read_text())
    return Team(
        tuple(OwnedPlayer(p["id"], p["selling_price"]) for p in doc["players"]),
        doc["bank"],
        doc["free_transfers"],
    )


def run(args: argparse.Namespace) -> int:
    snap = SnapshotStore(args.data_dir).latest()
    if snap is None:
        print("error: no stored Snapshot; run `fpl-agent snapshot` first", file=sys.stderr)
        return 2
    rules = PlanRules(
        horizon=args.horizon,
        hit_margin=args.hit_margin,
        max_hits=args.max_hits,
        locks=frozenset(args.lock),
        bans=frozenset(args.ban),
    )
    try:
        plan = make_plan(snap, load_team(args.team), rules)
    except LocksClashError as e:
        print("these Locks and Bans clash:", file=sys.stderr)
        for c in e.clashing:
            print(f"  - {c}", file=sys.stderr)
        return 1
    print(render(plan))
    return 0


def _m(tenths: int) -> str:
    return f"{tenths / 10:.1f}m"


def _hit_line(plan: Plan) -> str:
    line = f"  Hit: {plan.hit_cost} points ({plan.hits} extra transfers)"
    if plan.hits and plan.evidence_margin > 0:
        played = plan.finished_gameweeks
        line += (
            f"; the gain had to clear its cost by margin {plan.hit_margin:.1f} plus "
            f"{plan.evidence_margin:.1f} more because only {played} "
            f"{'Gameweek has' if played == 1 else 'Gameweeks have'} been played"
        )
    return line


def render(plan: Plan) -> str:
    n = plan.names
    lines = [f"Plan for Gameweek {plan.gameweek} (Horizon {plan.horizon})"]
    for t in plan.transfers:
        lines.append(
            f"  transfer: {t.out_name} out ({_m(t.sell_price)}), "
            f"{t.in_name} in ({_m(t.buy_price)}), {t.points_diff:+.1f} projected"
        )
    if not plan.transfers:
        lines.append("  no transfers; free transfer banked")
    lines.append(_hit_line(plan))
    lines.append(
        f"  bank after: {_m(plan.bank_after)}; free transfers next GW: {plan.free_transfers_next}"
    )
    lines.append("  XI: " + ", ".join(n[p] for p in plan.starting_xi))
    lines.append("  bench: " + ", ".join(n[p] for p in plan.bench))
    lines.append(f"  captain {n[plan.captain]}, vice-captain {n[plan.vice_captain]}")
    lines.append(
        f"  projected {plan.projected_points:.1f} vs keeping the team {plan.keep_points:.1f}; "
        f"net {plan.net_gain:+.1f} after the Hit"
    )
    lines.extend(f"  warning: {w}" for w in plan.warnings)
    return "\n".join(lines)
