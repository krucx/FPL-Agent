"""Finished Gameweeks 11 to 13 for the browser test: recorded-shape FPL data, no network.

Each has final results and a saved Plan. The browser test records the owner's Approvals itself,
so the other specs start with an empty approval log.
"""

from pathlib import Path
from typing import Any

import httpx

from fpl_agent.fpl_client import FplClient
from fpl_agent.retro import RetrospectiveService
from fpl_agent.workflow.store import AgentStore, Run
from plan_helpers import OWNED_IDS, snapshot

ENTRY = 1
FINISHED = (11, 12, 13)
WITHOUT_PLAN = 10
# The owner's 15 as a legal 3-4-3 with the reserve goalkeeper first on the bench.
PRE_RUN_XI = [10, 11, 21, 31, 14, 24, 34, 44, 67, 77, 87]
PRE_RUN_BENCH = [20, 41, 51, 54]
# Each Plan sells midfielder 54 for 64 and starts 64 instead of 44.
SOLD, BOUGHT = 54, 64
PLAN_XI = [10, 11, 21, 31, 14, 24, 34, BOUGHT, 67, 77, 87]
PLAN_BENCH = [20, 41, 51, 44]


def finished_gameweeks(data_dir: Path, players: list[dict[str, Any]]) -> RetrospectiveService:
    assert sorted([*PRE_RUN_XI, *PRE_RUN_BENCH]) == sorted(OWNED_IDS)
    captain, vice, chosen = 31, 21, 14
    store = AgentStore(data_dir / "agent.db")
    for gw in FINISHED:
        store.save_run(
            Run(
                run_id=f"final-{gw}",
                status="done",
                started_at=f"2026-09-{gw:02d}T10:00:00+00:00",
                gameweek=gw,
                plan={
                    "transfers": [{"out_id": SOLD, "in_id": BOUGHT}],
                    "starting_xi": PLAN_XI,
                    "bench": PLAN_BENCH,
                    "captain": captain,
                    "vice_captain": vice,
                },
                projections={str(p["id"]): {"by_gameweek": {str(gw): 4.0}} for p in players},
                pre_run_team={
                    "player_ids": OWNED_IDS,
                    "free_transfers": 1,
                    "transfers_made": 0,
                    "hit_points_per_transfer": 4,
                },
            )
        )

    picks = {
        "active_chip": None,
        "automatic_subs": [],
        "entry_history": {"event_transfers_cost": 0},
        "picks": [
            {
                "element": pid,
                "position": position,
                "multiplier": 2 if pid == chosen else int(position <= 11),
                "is_captain": pid == chosen,
                "is_vice_captain": pid == vice,
            }
            for position, pid in enumerate([*PRE_RUN_XI, *PRE_RUN_BENCH], start=1)
        ],
    }
    rules = snapshot(players).bootstrap
    routes: dict[str, Any] = {
        "/api/bootstrap-static/": {
            "events": [
                {"id": gw, "finished": gw != 14, "data_checked": gw != 14}
                for gw in (WITHOUT_PLAN, *FINISHED, 14)
            ],
            "elements": players,
            "teams": [],
            **{k: rules[k] for k in ("element_types", "game_settings")},
        },
        "/api/fixtures/": [],
        f"/api/entry/{ENTRY}/history/": {
            "current": [
                {"event": WITHOUT_PLAN, "points": 41},
                *({"event": g, "points": 52} for g in FINISHED),
            ]
        },
        f"/api/entry/{ENTRY}/transfers/": [],
    }
    for gw in FINISHED:
        routes[f"/api/entry/{ENTRY}/event/{gw}/picks/"] = picks
        routes[f"/api/event/{gw}/live/"] = {
            "elements": [
                {
                    "id": p["id"],
                    "stats": {"total_points": 8 if p["id"] == BOUGHT else 3, "minutes": 90},
                }
                for p in players
            ]
        }
    transport = httpx.MockTransport(
        lambda request: (
            httpx.Response(200, json=routes[request.url.path])
            if request.url.path in routes
            else httpx.Response(404)
        )
    )
    return RetrospectiveService(
        data_dir, client=FplClient(transport=transport, min_interval_s=0), entry_id=ENTRY
    )
