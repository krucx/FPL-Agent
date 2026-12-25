"""Turn a Snapshot, the current team and a Plan into what the review page shows.

Every number here is computed from the Snapshot by code (ADR 0001). Prices are tenths of a
million. Availability comes from FPL's own status and chance fields, never from news text.
"""

from __future__ import annotations

from typing import Any

from fpl_agent.plan import Plan, Projection, Team
from fpl_agent.snapshot import Snapshot

POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


class Squad:
    """Lookups over one Snapshot for rendering players."""

    def __init__(self, snap: Snapshot, proj: dict[int, Projection]) -> None:
        boot = snap.bootstrap
        self.snap = snap
        self.proj = proj
        self.players = {p["id"]: p for p in boot["elements"]}
        self.clubs = {t["id"]: t for t in boot["teams"]}
        self.types = {t["id"]: t for t in boot["element_types"]}
        self.gws = sorted(next(iter(proj.values())).by_gameweek)

    def player(self, pid: int, price: int | None = None) -> dict[str, Any]:
        p = self.players[pid]
        pr = self.proj[pid]
        chance = p.get("chance_of_playing_next_round")
        return {
            "id": pid,
            "name": p["web_name"],
            "position": POSITIONS.get(p["element_type"], "?"),
            "club": self.clubs[p["team"]]["short_name"],
            "price": p["now_cost"] if price is None else price,
            "current_price": p["now_cost"],
            "status": p.get("status", "a"),
            "chance": chance,
            "news": p.get("news", ""),
            "projected_points": round(pr.by_gameweek[self.gws[0]], 2),
            "horizon_points": round(pr.total, 2),
        }

    def pick_xi(self, ids: list[int]) -> tuple[list[int], list[int]]:
        """Best XI for the next Gameweek by Projection, within the formation limits."""
        g0 = self.gws[0]

        def key(i: int) -> tuple[float, int]:
            return (-self.proj[i].by_gameweek[g0], i)

        pos = {i: self.players[i]["element_type"] for i in ids}
        chosen: list[int] = []
        for t, info in self.types.items():
            chosen += sorted((i for i in ids if pos[i] == t), key=key)[: info["squad_min_play"]]
        size = self.snap.rules.squad_play
        count = {t: sum(1 for i in chosen if pos[i] == t) for t in self.types}
        for i in sorted((i for i in ids if i not in chosen), key=key):
            if len(chosen) == size:
                break
            if count[pos[i]] < self.types[pos[i]]["squad_max_play"]:
                chosen.append(i)
                count[pos[i]] += 1
        xi = sorted(chosen, key=lambda i: (pos[i], key(i)))
        bench = sorted((i for i in ids if i not in chosen), key=lambda i: (pos[i] != 1, key(i)))
        return xi, bench


def current_team_view(
    sq: Squad, team: Team, captain: int | None, vice_captain: int | None
) -> dict[str, Any]:
    price = {o.player_id: o.selling_price for o in team.players}
    xi, bench = sq.pick_xi(list(price))
    return {
        "xi": [sq.player(i, price[i]) for i in xi],
        "bench": [sq.player(i, price[i]) for i in bench],
        "captain": captain,
        "vice_captain": vice_captain,
        "bank": team.bank,
        "free_transfers": team.free_transfers,
    }


def fixture_grid(sq: Squad, club_ids: list[int]) -> dict[str, Any]:
    gws = sq.gws
    by: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for f in sq.snap.fixtures:
        gw = f.get("event")
        if gw not in gws:
            continue
        for me, other, home, diff in (
            (f["team_h"], f["team_a"], True, f["team_h_difficulty"]),
            (f["team_a"], f["team_h"], False, f["team_a_difficulty"]),
        ):
            by.setdefault((me, gw), []).append(
                {"opponent": sq.clubs[other]["short_name"], "home": home, "difficulty": diff}
            )
    rows = []
    for cid in sorted(set(club_ids)):
        cells = []
        for gw in gws:
            fx = by.get((cid, gw), [])
            kind = "blank" if not fx else "double" if len(fx) > 1 else "single"
            cells.append({"gameweek": gw, "kind": kind, "fixtures": fx})
        rows.append({"team_id": cid, "team": sq.clubs[cid]["short_name"], "cells": cells})
    return {"gameweeks": gws, "rows": rows}


def replacement_insights(sq: Squad, fixtures: int = 3) -> dict[str, dict[str, Any]]:
    """What the replacement modal shows per player: the agent's projection for the next Gameweek,
    FPL form, ownership and each club's next fixtures. All from the Snapshot, never from a model."""
    g0 = sq.gws[0]
    upcoming: dict[int, list[dict[str, Any]]] = {}
    for f in sorted(
        (f for f in sq.snap.fixtures if f.get("event") is not None and f["event"] >= g0),
        key=lambda f: (f["event"], f.get("kickoff_time") or "", f.get("id", 0)),
    ):
        for me, other, home, diff in (
            (f["team_h"], f["team_a"], True, f["team_h_difficulty"]),
            (f["team_a"], f["team_h"], False, f["team_a_difficulty"]),
        ):
            upcoming.setdefault(me, []).append(
                {
                    "gameweek": f["event"],
                    "opponent": sq.clubs[other]["short_name"],
                    "home": home,
                    "difficulty": diff,
                }
            )
    return {
        str(pid): {
            "projected_points": round(sq.proj[pid].by_gameweek[g0], 2),
            "form": float(p.get("form") or 0),
            "ownership": float(p.get("selected_by_percent") or 0),
            "fixtures": upcoming.get(p["team"], [])[:fixtures],
        }
        for pid, p in sq.players.items()
        if pid in sq.proj
    }


def doubtful_warnings(sq: Squad, ids: list[int]) -> list[str]:
    out = []
    for i in ids:
        p = sq.players[i]
        chance = p.get("chance_of_playing_next_round")
        if p.get("status", "a") == "d" or (chance is not None and chance < 100):
            tail = f" ({chance}% chance of playing)" if chance is not None else ""
            out.append(f"Doubtful: {p['web_name']}{tail}")
    return out


def plan_view(
    sq: Squad,
    plan: Plan,
    plan_id: str,
    *,
    old_prices: dict[int, int],
    extra_warnings: list[str],
) -> dict[str, Any]:
    squad = [*plan.starting_xi, *plan.bench]
    return {
        "id": plan_id,
        "gameweek": plan.gameweek,
        "horizon": plan.horizon,
        "transfers": [
            {
                "out": sq.player(t.out_id, t.sell_price),
                "in": sq.player(t.in_id, t.buy_price),
                "points_diff": round(t.points_diff, 2),
            }
            for t in plan.transfers
        ],
        "bank_after": plan.bank_after,
        "hit_cost": plan.hit_cost,
        "hits": plan.hits,
        "free_transfers_used": plan.free_transfers_used,
        "free_transfers_next": plan.free_transfers_next,
        "captain": sq.player(plan.captain),
        "vice_captain": sq.player(plan.vice_captain),
        "xi": [sq.player(i, old_prices.get(i)) for i in plan.starting_xi],
        "bench": [sq.player(i, old_prices.get(i)) for i in plan.bench],
        "projected_points": round(plan.projected_points, 2),
        "keep_points": round(plan.keep_points, 2),
        "net_gain": round(plan.net_gain, 2),
        "chip": None,
        "warnings": [*plan.warnings, *doubtful_warnings(sq, squad), *extra_warnings],
    }


def swap_candidates(sq: Squad, per_position: int = 10) -> list[dict[str, Any]]:
    """Best players per position by Horizon points, for the edit path. The page hides the squad."""
    out: list[dict[str, Any]] = []
    for t in sorted(sq.types):
        ids = sorted(
            (i for i, p in sq.players.items() if p["element_type"] == t and sq.proj[i].total > 0),
            key=lambda i: (-sq.proj[i].total, i),
        )
        out += [sq.player(i) for i in ids[:per_position]]
    return out
