"""Recorded-shape fixtures for the Plan tests: a small synthetic league on the real field names.

The game settings, chips and element types are the recorded ones in fixtures/bootstrap-static.json;
players and fixtures are built here so each test controls exactly the numbers it asserts on.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplResponse
from fpl_agent.plan import OwnedPlayer, Team
from fpl_agent.snapshot import Snapshot

FIXTURES = Path(__file__).parent / "fixtures"
TAKEN = datetime(2026, 12, 4, 11, 0, tzinfo=UTC)
GW = 14
LAST_GW = 38
GK, DEF, MID, FWD = 1, 2, 3, 4
BASE_PPG = 2.0
OWNED_PPG = 4.0
COST = {GK: 45, DEF: 45, MID: 60, FWD: 65}
CLUBS = 8


def player(
    pid: int, team: int, pos: int, ppg: float = BASE_PPG, cost: int | None = None, **kw: Any
) -> dict[str, Any]:
    return {
        "id": pid,
        "web_name": f"P{pid}",
        "team": team,
        "element_type": pos,
        "now_cost": COST[pos] if cost is None else cost,
        "status": "a",
        "news": "",
        "chance_of_playing_next_round": None,
        "form": str(ppg),
        "points_per_game": str(ppg),
        "minutes": 0,
        **kw,
    }


def universe() -> list[dict[str, Any]]:
    """8 clubs x (1 GK, 3 DEF, 3 MID, 2 FWD); ids are team*10 + slot."""
    out = []
    for t in range(1, CLUBS + 1):
        slots = [GK, DEF, DEF, DEF, MID, MID, MID, FWD, FWD]
        for i, pos in enumerate(slots):
            out.append(player(t * 10 + i, t, pos))
    return out


def fixtures(
    *,
    doubles: dict[int, list[int]] | None = None,
    blanks: dict[int, list[int]] | None = None,
    clubs: int = CLUBS,
) -> list[dict[str, Any]]:
    """Each club plays once per GW (pairs 1v2, 3v4 ...; home swaps each GW).

    doubles: team -> GWs with an extra match; blanks: team -> GWs with no match.
    """
    out: list[dict[str, Any]] = []
    fid = 1

    def add(gw: int, h: int, a: int) -> None:
        nonlocal fid
        out.append(
            {
                "id": fid,
                "event": gw,
                "team_h": h,
                "team_a": a,
                "team_h_difficulty": 3,
                "team_a_difficulty": 3,
            }
        )
        fid += 1

    for gw in range(GW, GW + 6):
        for a in range(1, clubs + 1, 2):
            h, b = (a, a + 1) if gw % 2 == 0 else (a + 1, a)
            if gw in (blanks or {}).get(a, []) or gw in (blanks or {}).get(a + 1, []):
                continue
            add(gw, h, b)
    for team, gws in (doubles or {}).items():
        other = team + 1 if team % 2 else team - 1
        for gw in gws:
            add(gw, team, other)
    return out


def snapshot(
    players: list[dict[str, Any]] | None = None,
    fix: list[dict[str, Any]] | None = None,
) -> Snapshot:
    boot = json.loads((FIXTURES / "bootstrap-static.json").read_text())
    boot["elements"] = players if players is not None else universe()
    boot["teams"] = [
        {"id": t, "name": f"Club {t}", "short_name": f"C{t:02d}"} for t in range(1, CLUBS + 1)
    ]
    boot["events"] = [
        {
            "id": g,
            "deadline_time": "2026-12-05T11:00:00Z",
            "finished": False,  # no minutes history in the synthetic league
            "is_next": g == GW,
            "is_current": g == GW - 1,
        }
        for g in range(1, LAST_GW + 1)
    ]
    resp = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", TAKEN, boot),
        "/fixtures/": FplResponse("/fixtures/", TAKEN, fix if fix is not None else fixtures()),
    }
    return Snapshot(GW, TAKEN, resp)


# the owner's 15: ids chosen so no club has more than 3
OWNED_IDS = [10, 20, 11, 21, 31, 41, 51, 14, 24, 34, 44, 54, 67, 77, 87]


def owned_players(players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make the owner's players clearly the best in the league (ppg 4 vs 2)."""
    return [
        dict(p, form=str(OWNED_PPG), points_per_game=str(OWNED_PPG)) if p["id"] in OWNED_IDS else p
        for p in players
    ]


def team(bank: int = 0, free_transfers: int = 1) -> Team:
    return Team(tuple(OwnedPlayer(i, COST_OF[i]) for i in OWNED_IDS), bank, free_transfers)


def _cost_of() -> dict[int, int]:
    return {p["id"]: p["now_cost"] for p in universe()}


COST_OF = _cost_of()


NEXT_GW = GW + 1
NEXT_DEADLINE = "2026-12-12T13:30:00Z"
LIVE_TAKEN = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)


def rolled_snapshot(
    players: list[dict[str, Any]] | None = None,
    fix: list[dict[str, Any]] | None = None,
    *,
    finished: bool = False,
    taken: datetime = LIVE_TAKEN,
) -> Snapshot:
    """The same league after GW14's Deadline once FPL has rolled over: GW14 is in play (or
    finished and confirmed when `finished`), GW15 is next."""
    base = snapshot(players, fix)
    boot = json.loads(json.dumps(base.bootstrap))
    for e in boot["events"]:
        g = e["id"]
        e["is_current"], e["is_next"] = g == GW, g == NEXT_GW
        if g > GW:
            e["deadline_time"] = NEXT_DEADLINE
        if g < GW:
            e["finished"] = e["data_checked"] = False  # keep projections comparable
        if g == GW:
            e["finished"] = e["data_checked"] = finished
    resp = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", taken, boot),
        "/fixtures/": FplResponse("/fixtures/", taken, base.fixtures),
    }
    return Snapshot(NEXT_GW, taken, resp)
