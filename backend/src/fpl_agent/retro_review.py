"""The Retrospective's "Your team" and "Club and position trends" parts, and its notes.

The "Cards and experts" part is in `retro_cards`; its rows are cited here too.

Everything here is deterministic code (spec T1, T3). The notes the LLM writes may only cite a row
from these parts; when it fails, the three largest rows become the notes.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from fpl_agent.llm.grounding import Problem
from fpl_agent.retro_cards import card_rows
from fpl_agent.shortlist.dataset import fit_to_play
from fpl_agent.workflow.lessons import EVIDENCE_WINDOW, MIN_EVIDENCE_GWS, POSITIONS, LessonEvidence

NOTE_KINDS = ("went_well", "went_wrong", "improve")
_BUCKET = {"well": "went_well", "wrong": "went_wrong", "improve": "improve"}
DEFAULT_TEAM_LIMIT = 3


def team_review(
    *,
    gameweek: int,
    bootstrap: Mapping[str, Any],
    deadline_bootstrap: Mapping[str, Any] | None,
    picks: Mapping[str, Any],
    live: Mapping[int, Mapping[str, Any]],
    transfers: Sequence[Mapping[str, Any]],
    projections: Mapping[int, float],
    pre_run_team: Mapping[str, Any] | None,
    team_limit: int = DEFAULT_TEAM_LIMIT,
) -> dict[str, Any]:
    """Each squad player's projected and actual points, and the transfers in against out."""
    elements = {int(p["id"]): p for p in bootstrap.get("elements", [])}
    selected = picks.get("picks", [])
    squad = {int(p["element"]) for p in selected}
    prices = (pre_run_team or {}).get("selling_prices")
    bank = (pre_run_team or {}).get("bank")
    available = prices is not None and bank is not None and deadline_bootstrap is not None
    at_deadline = {int(p["id"]): p for p in (deadline_bootstrap or {}).get("elements", [])}

    def actual(pid: int) -> int:
        return int(live.get(pid, {}).get("total_points", 0))

    def name(pid: int) -> str:
        return str(elements.get(pid, {}).get("web_name", f"Player {pid}"))

    def points(pid: int) -> dict[str, Any]:
        return {
            "id": pid,
            "name": name(pid),
            "projected": _round(projections.get(pid)),
            "actual": actual(pid),
        }

    players = []
    for pick in selected:
        pid = int(pick["element"])
        selling = prices.get(str(pid)) if prices is not None else None
        alternative = (
            _alternative(pid, int(selling), int(bank or 0), squad, at_deadline, live, team_limit)
            if available and selling is not None
            else None
        )
        if alternative is not None:
            alternative["name"] = name(alternative["id"])
        players.append(
            {
                **points(pid),
                "cite": f"player:{pid}",
                "position": POSITIONS.get(int(elements.get(pid, {}).get("element_type", 0)), ""),
                "role": "starter" if int(pick.get("position", 16)) <= 11 else "bench",
                "captain": bool(pick.get("is_captain")),
                "vice_captain": bool(pick.get("is_vice_captain")),
                "minutes": int(live.get(pid, {}).get("minutes", 0)),
                "alternative": alternative,
            }
        )
    moves = []
    for move in transfers:
        into, out = int(move["element_in"]), int(move["element_out"])
        moves.append(
            {
                "cite": f"transfer:{out}-{into}",
                "in": points(into),
                "out": points(out),
                "difference": actual(into) - actual(out),
            }
        )
    return {
        "gameweek": gameweek,
        "players": players,
        "transfers": moves,
        "alternatives_available": available,
    }


def _alternative(
    pid: int,
    selling_price: int,
    bank: int,
    squad: set[int],
    at_deadline: Mapping[int, Mapping[str, Any]],
    live: Mapping[int, Mapping[str, Any]],
    team_limit: int,
) -> dict[str, Any] | None:
    """The top scorer in his position who was available and affordable at the Deadline.

    Affordable means the price fits the bank plus this player's selling price; a club may not
    exceed the squad limit once he is sold. Owned players are not alternatives.
    """
    sold = at_deadline.get(pid)
    if sold is None:
        return None
    budget = bank + selling_price
    clubs: dict[int, int] = {}
    for owned in squad - {pid}:
        if owned in at_deadline:
            club = int(at_deadline[owned]["team"])
            clubs[club] = clubs.get(club, 0) + 1
    best: tuple[int, int] | None = None
    for cid, candidate in at_deadline.items():
        if (
            cid in squad
            or candidate["element_type"] != sold["element_type"]
            or int(candidate["now_cost"]) > budget
            or not fit_to_play(
                candidate.get("status") or "a", candidate.get("chance_of_playing_next_round")
            )
            or clubs.get(int(candidate["team"]), 0) >= team_limit
        ):
            continue
        score = int(live.get(cid, {}).get("total_points", 0))
        if best is None or (score, -cid) > (best[0], -best[1]):
            best = (score, cid)
    if best is None:
        return None
    score, cid = best
    return {"id": cid, "price": int(at_deadline[cid]["now_cost"]) / 10, "actual": score}


def club_position_trends(
    *,
    gameweek: int,
    evidence: Mapping[int, Sequence[LessonEvidence]],
    stats: Mapping[int, Mapping[int, Mapping[str, Any]]],
    bootstrap: Mapping[str, Any],
    owned: Collection[tuple[int, int]],
) -> dict[str, Any]:
    """Actual against projected per club and position over the last five finished Gameweeks.

    A group the owner holds is cold when it fell short of its projection in at least three of the
    window's Gameweeks and over the window; a group the owner lacks is hot in the mirror case.
    """
    window = sorted(gw for gw in evidence if gw <= gameweek)[-EVIDENCE_WINDOW:]
    members: dict[tuple[int, int], list[int]] = {}
    for player in bootstrap.get("elements", []):
        key = (int(player["team"]), int(player["element_type"]))
        members.setdefault(key, []).append(int(player["id"]))
    weeks: dict[tuple[int, int], list[tuple[int, float, int]]] = {}
    clubs: dict[tuple[int, int], str] = {}
    for gw in window:
        for row in evidence[gw]:
            key = (row.team, row.position)
            clubs[key] = row.club
            weeks.setdefault(key, []).append((gw, row.projected, row.actual))
    groups: list[dict[str, Any]] = []
    for key, rows in weeks.items():
        projected = sum(p for _, p, _ in rows)
        total = sum(a for _, _, a in rows)
        below = sum(1 for _, p, a in rows if a < p)
        above = sum(1 for _, p, a in rows if a > p)
        difference = round(total - projected, 1)
        holds = key in owned
        flag = None
        if holds and below >= MIN_EVIDENCE_GWS and difference < 0:
            flag = "cold_owned"
        elif not holds and above >= MIN_EVIDENCE_GWS and difference > 0:
            flag = "hot_unowned"
        goals = clean = 0
        xg = 0.0
        for gw, _, _ in rows:
            played = [stats.get(gw, {}).get(pid, {}) for pid in members.get(key, [])]
            goals += sum(int(s.get("goals_scored", 0)) for s in played)
            clean += max([int(s.get("clean_sheets", 0)) for s in played], default=0)
            xg += sum(float(s.get("expected_goals") or 0) for s in played)
        groups.append(
            {
                "cite": f"trend:{key[0]}-{key[1]}",
                "club": clubs[key],
                "position": POSITIONS.get(key[1], str(key[1])),
                "projected": round(projected, 1),
                "actual": total,
                "difference": difference,
                "below": below,
                "above": above,
                "goals": goals,
                "clean_sheets": clean,
                "xg": round(xg, 2),
                "owned": holds,
                "flag": flag,
            }
        )
    groups.sort(key=lambda g: (g["flag"] is None, -abs(g["difference"]), g["cite"]))
    return {"gameweeks": window, "groups": groups}


def review_rows(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every finding the notes may cite: a stable id, a plain sentence and its size in points."""
    rows: list[dict[str, Any]] = []

    def add(row_id: str, kind: str, size: float, text: str) -> None:
        rows.append({"id": row_id, "kind": kind, "size": round(abs(size), 1), "text": text})

    actual, projected = doc.get("actual_points"), doc.get("projected_points")
    delta = doc.get("projection_delta")
    if projected is None:
        add("headline", "well", 0, f"Scored {actual} points.")
    else:
        add(
            "headline",
            "well" if (delta or 0) >= 0 else "wrong",
            delta or 0,
            f"Scored {actual} points against {projected} projected.",
        )
    captain = doc.get("captain") or {}
    if captain.get("points_lost"):
        add(
            "captain",
            "wrong",
            captain["points_lost"],
            f"Captain {captain.get('chosen_name')} scored {captain['points_lost']} fewer points "
            f"than {captain.get('best_name')} in your starting XI.",
        )
    team = doc.get("team") or {}
    for p in team.get("players", []):
        if p["projected"] is not None:
            gap = p["actual"] - p["projected"]
            add(
                p["cite"],
                "well" if gap >= 0 else "wrong",
                gap,
                f"{p['name']} scored {p['actual']} against {p['projected']} projected.",
            )
        alt = p.get("alternative")
        if alt and alt["actual"] > p["actual"]:
            add(
                f"alternative:{p['id']}",
                "wrong",
                alt["actual"] - p["actual"],
                f"{alt['name']} ({alt['price']}m) scored {alt['actual']} and was affordable "
                f"in place of {p['name']} ({p['actual']}).",
            )
    for t in team.get("transfers", []):
        add(
            t["cite"],
            "well" if t["difference"] >= 0 else "wrong",
            t["difference"],
            f"{t['in']['name']} in scored {t['in']['actual']} and {t['out']['name']} out "
            f"scored {t['out']['actual']}.",
        )
    window = (doc.get("trends") or {}).get("gameweeks") or []
    span = f"Gameweeks {window[0]} to {window[-1]}" if window else "the last Gameweeks"
    for g in (doc.get("trends") or {}).get("groups", []):
        if g["flag"] == "cold_owned":
            text = (
                f"You hold {g['club']} {g['position']}, {abs(g['difference'])} points under "
                f"projection over {span}."
            )
        elif g["flag"] == "hot_unowned":
            text = (
                f"You hold no {g['club']} {g['position']}, who scored {g['difference']} points "
                f"over projection across {span}."
            )
        else:
            continue
        add(g["cite"], "improve", g["difference"], text)
    for row_id, kind, size, text in card_rows(doc):
        add(row_id, kind, size, text)
    return rows


def check_notes(notes: Any, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Problems that make the notes ungrounded: a note without a real citation fails (T3)."""
    valid = {row["id"] for row in rows}
    problems: list[str] = []
    count = 0
    for kind in NOTE_KINDS:
        for item in (notes or {}).get(kind, []):
            count += 1
            text = item.get("text") if isinstance(item, dict) else None
            cite = item.get("cite") if isinstance(item, dict) else None
            if not isinstance(text, str) or not text.strip():
                problems.append(Problem("empty_note", f"a {kind} note has no text"))
            if cite not in valid:
                message = f"note {text!r} cites {cite!r}, which is not a row of the review"
                problems.append(Problem("unknown_row", message))
    if count == 0:
        problems.append(Problem("no_notes", "the review has no notes"))
    return problems


def code_notes(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The three largest findings, so the notes are never empty (T3)."""
    notes: dict[str, Any] = {kind: [] for kind in NOTE_KINDS}
    for row in sorted(rows, key=lambda r: (-r["size"], r["id"]))[:3]:
        notes[_BUCKET[row["kind"]]].append({"text": row["text"], "cite": row["id"]})
    notes["source"] = "code"
    return notes


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)
