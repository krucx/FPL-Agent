"""A finished Gameweek 13: recorded-shape FPL routes and what the app saved before it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fpl_agent.workflow.store import AgentStore, Run

GW = 13
ENTRY = 5
# 1-11 start and 12-15 sit on the bench; 16 is the player the agent wanted to buy.
NAMES = {pid: f"Player{chr(ord('A') + pid)}" for pid in range(1, 18)}
XI = list(range(1, 12))
BENCH = [12, 13, 14, 15]


def picks(
    *,
    captain: int = 2,
    vice: int = 3,
    xi: list[int] = XI,
    bench: list[int] = BENCH,
    chip: str | None = None,
    automatic_subs: list[dict[str, int]] | None = None,
) -> dict[str, Any]:
    return {
        "active_chip": chip,
        "automatic_subs": automatic_subs or [],
        "entry_history": {"event_transfers_cost": 0},
        "picks": [
            {
                "element": pid,
                "position": position,
                "multiplier": 2 if pid == captain else 1 if position <= 11 else 0,
                "is_captain": pid == captain,
                "is_vice_captain": pid == vice,
            }
            for position, pid in enumerate([*xi, *bench], start=1)
        ],
    }


# A legal squad for the no-transfer baseline: a 3-4-3 XI, the reserve goalkeeper first on the
# bench, and 16 and 17 midfielders like 15.
POSITIONS = dict(enumerate([1, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 1, 2, 2, 3, 3, 3], start=1))
RECORDED_BOOTSTRAP = Path(__file__).parents[1] / "fixtures" / "bootstrap-static.json"
PRE_RUN_TEAM = {
    "player_ids": list(range(1, 16)),
    "free_transfers": 0,
    "transfers_made": 0,
    "hit_points_per_transfer": 4,
}


def final_gameweek(
    routes: dict[str, Any],
    *,
    gameweek: int = GW,
    final: bool = True,
    rules: bool = False,
    **chosen: Any,
) -> None:
    """`rules` adds FPL's recorded squad rules and real positions, for the baseline comparison."""
    recorded = json.loads(RECORDED_BOOTSTRAP.read_text())
    routes["/api/bootstrap-static/"] = {
        "events": [{"id": gameweek, "finished": True, "data_checked": final}],
        "elements": [
            {
                "id": pid,
                "web_name": name,
                "element_type": POSITIONS[pid] if rules else 3,
                "team": 1,
            }
            for pid, name in NAMES.items()
        ],
        "teams": [],
        **({k: recorded[k] for k in ("element_types", "game_settings")} if rules else {}),
    }
    routes[f"/api/entry/{ENTRY}/event/{gameweek}/picks/"] = picks(**chosen)
    routes[f"/api/entry/{ENTRY}/history/"] = {"current": [{"event": gameweek, "points": 52}]}
    routes[f"/api/entry/{ENTRY}/transfers/"] = []
    routes[f"/api/event/{gameweek}/live/"] = {
        "elements": [{"id": pid, "stats": {"total_points": 2, "minutes": 90}} for pid in NAMES]
    }
    routes["/api/fixtures/"] = []


def save_run(
    data_dir: Path,
    *,
    gameweek: int = GW,
    run_id: str = "run-13",
    pre_run_team: dict[str, Any] | None = None,
    chip: str | None = None,
    shortlist: list[dict[str, Any]] | None = None,
    **plan: Any,
) -> AgentStore:
    """The agent's recommendation: sell 15, buy 16, captain 2, vice 3."""
    store = AgentStore(data_dir / "agent.db")
    store.save_run(
        Run(
            run_id=run_id,
            status="done",
            started_at=f"2026-11-{gameweek:02d}T10:00:00+00:00",
            gameweek=gameweek,
            plan={
                "transfers": [{"out_id": 15, "in_id": 16}],
                "starting_xi": XI,
                "bench": [12, 13, 14, 16],
                "captain": 2,
                "vice_captain": 3,
                "projected_points": 250.0,  # Horizon points, not one Gameweek's
                **plan,
            },
            projections={
                str(pid): {"by_gameweek": {str(gameweek): 4.0, str(gameweek + 1): 15.0}}
                for pid in NAMES
            },
            chip_report={"recommended": {"name": chip}} if chip else None,
            pre_run_team=pre_run_team,
            shortlist=shortlist or [],
        )
    )
    return store


def approve(data_dir: Path, *, plan_id: str = "plan-13", **patch: Any) -> None:
    entry = {
        "plan_id": plan_id,
        "gameweek": GW,
        "approved_at": "2026-11-13T11:00:00+00:00",
        "transfers": [[15, 16]],
        "captain": 4,
        "vice_captain": 3,
        "chip": None,
        "starting_xi": XI,
        "bench": [12, 13, 14, 16],
        **patch,
    }
    with (data_dir / "approvals.jsonl").open("a") as file:
        file.write(json.dumps(entry) + "\n")


def applied(data_dir: Path, *, plan_id: str = "plan-13") -> None:
    event = {"plan_id": plan_id, "gameweek": GW, "success": True}
    with (data_dir / "apply-events.jsonl").open("a") as file:
        file.write(json.dumps(event) + "\n")
