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
from plan_helpers import OWNED_IDS

ENTRY = 1
FINISHED = (11, 12, 13)


def finished_gameweeks(data_dir: Path, players: list[dict[str, Any]]) -> RetrospectiveService:
    xi, bench = OWNED_IDS[:11], OWNED_IDS[11:]
    captain, vice, chosen = xi[4], xi[5], xi[7]
    bought = next(p["id"] for p in players if p["id"] not in OWNED_IDS)
    store = AgentStore(data_dir / "agent.db")
    for gw in FINISHED:
        store.save_run(
            Run(
                run_id=f"final-{gw}",
                status="done",
                started_at=f"2026-09-{gw:02d}T10:00:00+00:00",
                gameweek=gw,
                plan={
                    "transfers": [{"out_id": bench[-1], "in_id": bought}],
                    "starting_xi": xi,
                    "bench": bench,
                    "captain": captain,
                    "vice_captain": vice,
                },
                projections={str(p["id"]): {"by_gameweek": {str(gw): 4.0}} for p in players},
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
            for position, pid in enumerate(OWNED_IDS, start=1)
        ],
    }
    routes: dict[str, Any] = {
        "/api/bootstrap-static/": {
            "events": [
                {"id": gw, "finished": gw in FINISHED, "data_checked": gw in FINISHED}
                for gw in (*FINISHED, 14)
            ],
            "elements": players,
            "teams": [],
        },
        "/api/fixtures/": [],
        f"/api/entry/{ENTRY}/history/": {"current": [{"event": g, "points": 52} for g in FINISHED]},
        f"/api/entry/{ENTRY}/transfers/": [],
    }
    for gw in FINISHED:
        routes[f"/api/entry/{ENTRY}/event/{gw}/picks/"] = picks
        routes[f"/api/event/{gw}/live/"] = {
            "elements": [{"id": p["id"], "stats": {"total_points": 3}} for p in players]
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
