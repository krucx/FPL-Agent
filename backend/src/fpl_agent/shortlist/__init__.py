"""Grounded transfer-target Shortlist cards and owner Swipes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import LlmUnavailable, Router
from fpl_agent.plan import Team
from fpl_agent.shortlist.store import Swipe as Swipe
from fpl_agent.shortlist.store import list_swipes as list_swipes
from fpl_agent.snapshot import Snapshot

if TYPE_CHECKING:
    from fpl_agent.workflow.preferences import Preferences

ReactionKind = Literal["accept", "reject", "skip", "lock", "start", "no_preference"]
REASON_NODE = "shortlist_reasons"
REASON_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"reasons": {"type": "array", "items": {"type": "string"}, "maxItems": 22}},
    "required": ["reasons"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Reaction:
    player_id: int
    kind: ReactionKind


def build_shortlist(
    snap: Snapshot,
    team: Team,
    reasoner: Callable[[dict[str, object]], str] | None = None,
    *,
    projected_points: dict[int, float] | None = None,
) -> list[dict[str, object]]:
    boot = snap.bootstrap
    owned = {p.player_id for p in team.players}
    teams = {t["id"]: t for t in boot["teams"]}
    pos_limits = {t["id"]: (3 if t["id"] == 1 else 5) for t in boot["element_types"]}
    cards: list[dict[str, object]] = []
    for pos, limit in pos_limits.items():
        players = [p for p in boot["elements"] if p["element_type"] == pos and p["id"] not in owned]
        players.sort(
            key=lambda p: (-float(p.get("form") or 0), -int(p.get("total_points") or 0), p["id"])
        )
        for p in players[:limit]:
            fixtures = []
            for f in snap.fixtures:
                if f.get("event") != snap.gameweek or p["team"] not in (f["team_h"], f["team_a"]):
                    continue
                home = p["team"] == f["team_h"]
                opponent = teams[f["team_a"] if home else f["team_h"]]
                fixtures.append(
                    {
                        "opponent": opponent["short_name"],
                        "difficulty": f["team_h_difficulty"] if home else f["team_a_difficulty"],
                        "home": home,
                    }
                )
            form = float(p.get("form") or 0)
            reason = f"form {form:g}; {p.get('status') or 'available'} status."
            card: dict[str, object] = {
                "player_id": p["id"],
                "name": p["web_name"],
                "team": teams[p["team"]]["short_name"],
                "position": pos,
                "price": p["now_cost"] / 10,
                "form": form,
                "xgi": float(p.get("expected_goal_involvements") or 0),
                "availability": p.get("news")
                or ("Available" if p.get("status") == "a" else p.get("status", "Unknown")),
                "fixtures": fixtures,
                "reason": reason,
                "category": "transfer",
            }
            card["reason"] = _reason(snap, card, reason, reasoner)
            cards.append(card)
    own_players = [p for p in boot["elements"] if p["id"] in owned]
    own_players.sort(key=lambda p: (projected_points or {}).get(p["id"], float(p.get("form") or 0)))
    bench_ids = set(p["id"] for p in own_players[:4])
    if projected_points is not None:
        bench_ids = _current_bench_ids(snap, own_players, projected_points)
    for p in own_players:
        if p["id"] not in bench_ids:
            continue
        form = float(p.get("form") or 0)
        card = {
            "player_id": p["id"],
            "name": p["web_name"],
            "team": teams[p["team"]]["short_name"],
            "position": p["element_type"],
            "price": p["now_cost"] / 10,
            "form": form,
            "xgi": float(p.get("expected_goal_involvements") or 0),
            "availability": p.get("news")
            or ("Available" if p.get("status") == "a" else p.get("status", "Unknown")),
            "fixtures": [],
            "reason": f"form {form:g}; consider starting him.",
            "category": "bench",
        }
        card["reason"] = _reason(snap, card, str(card["reason"]), reasoner)
        cards.append(card)
    return cards


def _current_bench_ids(
    snap: Snapshot, players: list[dict[str, object]], projected: dict[int, float]
) -> set[int]:
    """Use the Snapshot's formation bounds to estimate the current XI and its four bench players."""
    positions = {p["id"]: p for p in snap.bootstrap["element_types"]}
    ranked = sorted(
        players,
        key=lambda p: (-projected.get(int(str(p["id"])), 0), int(str(p["id"]))),
    )
    starting: set[int] = set()
    for pos, bounds in positions.items():
        required = int(bounds["squad_min_play"])
        eligible = [p for p in ranked if p["element_type"] == pos]
        starting.update(int(str(p["id"])) for p in eligible[:required])
    limits = {pos: int(bounds["squad_max_play"]) for pos, bounds in positions.items()}
    counts = {
        pos: sum(p["element_type"] == pos for p in ranked if p["id"] in starting)
        for pos in positions
    }
    for p in ranked:
        pid, pos = int(str(p["id"])), int(str(p["element_type"]))
        if len(starting) >= snap.rules.squad_play:
            break
        if pid not in starting and counts[pos] < limits[pos]:
            starting.add(pid)
            counts[pos] += 1
    return {int(str(p["id"])) for p in players} - starting


def _reason(
    snap: Snapshot,
    card: dict[str, object],
    fallback: str,
    reasoner: Callable[[dict[str, object]], str] | None,
) -> str:
    if reasoner is None:
        return fallback
    try:
        proposed = reasoner(card)
    except Exception:
        return fallback
    if not isinstance(proposed, str):
        return fallback
    allowed_numbers = [float(str(card[k])) for k in ("price", "form", "xgi")]
    if check_grounding(
        proposed,
        snap,
        allowed_numbers=allowed_numbers,
        allowed_names=[str(card["name"]), str(card["team"])],
    ):
        return fallback
    return proposed


def reason_cards(
    cards: list[dict[str, object]],
    snap: Snapshot,
    router: Router | None,
    *,
    prompt_version: str | None = None,
) -> tuple[list[dict[str, object]], str | None]:
    """Ask once for grounded one-line reasons; use deterministic card reasons on any failure."""
    if not cards:
        return cards, None
    if router is None:
        return cards, "the time budget for LLM calls ran out"
    facts = [
        {
            k: card[k]
            for k in (
                "player_id",
                "name",
                "team",
                "price",
                "form",
                "xgi",
                "availability",
                "fixtures",
            )
        }
        for card in cards
    ]

    def validate_reasons(data: object) -> list[str]:
        if not isinstance(data, dict) or not isinstance(data.get("reasons"), list):
            return ["reasons must be a list"]
        reasons = data["reasons"]
        if len(reasons) != len(cards):
            return ["return exactly one reason per card, in order"]
        issues: list[str] = []
        for card, reason in zip(cards, reasons, strict=True):
            if not isinstance(reason, str) or len(reason) > 180:
                issues.append("each reason must be a short string")
                continue
            issues.extend(
                check_grounding(
                    reason,
                    snap,
                    allowed_numbers=[float(str(card[k])) for k in ("price", "form", "xgi")],
                    allowed_names=[str(card["name"]), str(card["team"])],
                )
            )
        return issues

    try:
        prompt = load_prompt("shortlist-reasons", prompt_version)
        user_prompt, system_prompt = prompt.render({"facts": str(facts)})
        result = router.call(
            REASON_NODE,
            user_prompt,
            prompt_version=f"{prompt.name}-{prompt.version}",
            prompt_name=prompt.name,
            grounding_retry_template=prompt.grounding_retry_template,
            system=system_prompt,
            schema=REASON_SCHEMA,
            validator=validate_reasons,
        )
        reasons = result.data["reasons"]
        return [
            {**card, "reason": reason} for card, reason in zip(cards, reasons, strict=True)
        ], None
    except (LlmUnavailable, KeyError, TypeError, ValueError) as e:
        return cards, str(e)


def apply_reactions(
    snap: Snapshot, team: Team, reactions: list[Reaction], prefs: Preferences
) -> tuple[dict[str, list[int]], Preferences]:
    from fpl_agent.workflow.preferences import ConvictionBet

    known = {p["id"] for p in snap.bootstrap["elements"]}
    owned = {p.player_id for p in team.players}
    if any(r.player_id not in known for r in reactions):
        raise ValueError("Swipe names a player not in the Snapshot")
    accepted, bans, locks, start_preferences = set(), set(), set(), set()
    bets = {b.player_id: b for b in prefs.conviction_bets}
    for r in reactions:
        if r.kind == "accept" and r.player_id not in owned:
            accepted.add(r.player_id)
        elif r.kind == "reject" and r.player_id not in owned:
            bans.add(r.player_id)
        elif r.kind == "lock":
            locks.add(r.player_id)
            if r.player_id in owned:
                bets[r.player_id] = ConvictionBet(player_id=r.player_id, kind="lock")
        elif r.kind == "start" and r.player_id in owned:
            start_preferences.add(r.player_id)
    return {
        "accepted": sorted(accepted),
        "bans": sorted(bans),
        "locks": sorted(locks),
        "start_preferences": sorted(start_preferences),
    }, prefs.model_copy(update={"conviction_bets": tuple(bets.values())})
