"""The Retrospective's "Cards and experts" part (spec T1, T4).

Deterministic code scores the Gameweek's Shortlist cards by the owner's Swipe, compares the
curated cards with code's top 8 from the shadow log (spec A9), and scores every expert pick the
research step returned, kept or dropped (spec R5). Expert track records are shown only: nothing
here feeds back into which experts count or how much (spec T4).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from fpl_agent.shortlist import CODE_TARGETS

# Swipe decisions in the order the owner reads them; "none" is a card left unswiped.
SWIPE_GROUPS = {
    "superlike": "Super liked",
    "accept": "Accepted",
    "reject": "Rejected",
    "skip": "Skipped",
    "start_pref": "Start",
    "no_pref": "No preference",
    "none": "Not swiped",
}


def card_outcomes(
    *,
    cards: Sequence[Mapping[str, Any]],
    swipes: Iterable[Mapping[str, Any]],
    points: Mapping[int, int],
    projections: Mapping[int, float],
) -> dict[str, Any]:
    """Each card's projected and actual points for the Gameweek, grouped by its Swipe."""
    decided = {int(s["player_id"]): str(s["decision"]) for s in swipes}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        pid = int(str(card["player_id"]))
        projected = projections.get(pid)
        grouped.setdefault(decided.get(pid, "none"), []).append(
            {
                "id": pid,
                "name": card.get("name"),
                "team": card.get("team"),
                "position": card.get("position"),
                "category": card.get("category"),
                "projected": None if projected is None else round(float(projected), 1),
                "actual": int(points.get(pid, 0)),
            }
        )
    groups = []
    for decision, label in SWIPE_GROUPS.items():
        members = grouped.get(decision)
        if not members:
            continue
        projected_values = [c["projected"] for c in members if c["projected"] is not None]
        actual = sum(c["actual"] for c in members)
        groups.append(
            {
                "cite": f"cards:{decision}",
                "decision": decision,
                "label": label,
                "cards": members,
                "actual": actual,
                "projected": round(sum(projected_values), 1) if projected_values else None,
                "average": round(actual / len(members), 1),
            }
        )
    return {"groups": groups}


def curation_comparison(
    *,
    shadow_rows: Iterable[Mapping[str, Any]],
    bench_ids: Collection[int],
    points: Mapping[int, int],
    names: Mapping[int, str],
) -> dict[str, Any]:
    """The curated transfer cards against code's top 8, both read from the Run's shadow log.

    Bench cards are owned players, so only transfer cards are compared with code's targets.
    """
    rows = list(shadow_rows)
    if not rows:
        return {
            "cite": "curation",
            "available": False,
            "reason": "This Run has no shadow log rows to compare.",
        }

    def side(key: str) -> dict[str, Any]:
        ranked = sorted(
            (r for r in rows if r.get(key) is not None and int(r["player_id"]) not in bench_ids),
            key=lambda r: int(r[key]),
        )
        players: list[dict[str, Any]] = [
            {
                "id": int(r["player_id"]),
                "name": names.get(int(r["player_id"]), f"Player {r['player_id']}"),
                "rank": int(r[key]),
                "actual": int(points.get(int(r["player_id"]), 0)),
            }
            for r in ranked
        ]
        actual = sum(p["actual"] for p in players)
        return {
            "players": players,
            "actual": actual,
            "average": round(actual / len(players), 1) if players else None,
        }

    curated, code = side("curated_rank"), side("code_rank")
    if not curated["players"]:
        return {
            "cite": "curation",
            "available": False,
            "reason": "The cards were picked by code, so there is no curation to compare.",
            "code": code,
        }
    both = {p["id"] for p in curated["players"]} & {p["id"] for p in code["players"]}
    return {
        "cite": "curation",
        "available": True,
        "curated": curated,
        "code": code,
        "code_targets": CODE_TARGETS,
        "both": len(both),
    }


def expert_picks(
    *, gameweek: int, experts: Mapping[str, Any] | None, points: Mapping[int, int]
) -> list[dict[str, Any]]:
    """Every pick the research step returned for the Gameweek, kept or dropped, with its points.

    A pick code could not match to one FPL player has no points and is counted unscored.
    """
    if not experts:
        return []
    picks: list[dict[str, Any]] = []
    for view in experts.get("views", []):
        for pick in view.get("picks", []):
            picks.append(_pick(gameweek, view, pick, True, None, points))
    for pick in experts.get("dropped", []):
        picks.append(_pick(gameweek, pick, pick, False, pick.get("why"), points))
    return picks


def _pick(
    gameweek: int,
    source: Mapping[str, Any],
    pick: Mapping[str, Any],
    kept: bool,
    why: str | None,
    points: Mapping[int, int],
) -> dict[str, Any]:
    pid = pick.get("player_id")
    return {
        "gameweek": gameweek,
        "expert": source.get("expert"),
        "publisher": source.get("publisher"),
        "link": source.get("link"),
        "player_id": pid,
        "name": pick.get("name"),
        "kept": kept,
        "why": why,
        "actual": None if pid is None else int(points.get(int(pid), 0)),
    }


def expert_records(picks: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each expert's season record: how their kept and their dropped picks scored.

    Experts are matched by name, as research does (spec A6). The records are listed by name and
    carry no weight: they are for the owner to read (spec T4).
    """
    by_expert: dict[str, list[Mapping[str, Any]]] = {}
    for pick in sorted(picks, key=lambda p: int(p["gameweek"])):
        by_expert.setdefault(_expert_key(str(pick.get("expert") or "")), []).append(pick)
    records = []
    for key, rows in by_expert.items():
        if not key:
            continue
        latest = rows[-1]
        records.append(
            {
                "expert": " ".join(str(latest["expert"]).split()),
                "publisher": latest.get("publisher"),
                "gameweeks": sorted({int(r["gameweek"]) for r in rows}),
                "kept": _tally([r for r in rows if r["kept"]]),
                "dropped": _tally([r for r in rows if not r["kept"]]),
            }
        )
    return sorted(records, key=lambda r: (r["expert"].casefold(), r["expert"]))


def _tally(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    scored = [int(r["actual"]) for r in rows if r.get("actual") is not None]
    return {
        "picks": len(rows),
        "actual": sum(scored),
        "average": round(sum(scored) / len(scored), 1) if scored else None,
        "unscored": len(rows) - len(scored),
    }


def _expert_key(name: str) -> str:
    return " ".join(name.casefold().split())


def card_rows(doc: Mapping[str, Any]) -> list[tuple[str, str, float, str]]:
    """The findings of this part the notes may cite: (id, kind, size, sentence)."""
    rows: list[tuple[str, str, float, str]] = []
    cards = doc.get("cards") or {}
    for g in cards.get("groups", []):
        count = len(g["cards"])
        plural = "card" if count == 1 else "cards"
        if g["projected"] is None:
            rows.append(
                (
                    g["cite"],
                    "well",
                    0,
                    f"The {count} {g['label']} {plural} scored {g['actual']} points.",
                )
            )
            continue
        gap = g["actual"] - g["projected"]
        # A card the owner turned down that beat its projection is a missed chance.
        turned_down = g["decision"] in ("reject", "skip", "none", "no_pref")
        kind = (
            ("wrong" if gap > 0 else "well") if turned_down else ("well" if gap >= 0 else "wrong")
        )
        rows.append(
            (
                g["cite"],
                kind,
                gap,
                f"The {count} {g['label']} {plural} scored {g['actual']} points against "
                f"{g['projected']} projected.",
            )
        )
    comparison = cards.get("comparison") or {}
    if comparison.get("available") and comparison["code"]["average"] is not None:
        curated, code = comparison["curated"]["average"], comparison["code"]["average"]
        rows.append(
            (
                comparison["cite"],
                "well" if curated >= code else "wrong",
                curated - code,
                f"Curated cards averaged {curated} points against {code} for code's top "
                f"{CODE_TARGETS}.",
            )
        )
    picks = (doc.get("experts") or {}).get("picks", [])
    kept = _tally([p for p in picks if p["kept"]])["average"]
    dropped = _tally([p for p in picks if not p["kept"]])["average"]
    if kept is not None and dropped is not None:
        rows.append(
            (
                "experts",
                "well" if kept >= dropped else "wrong",
                kept - dropped,
                f"Kept expert picks averaged {kept} points and dropped ones {dropped}.",
            )
        )
    return rows
