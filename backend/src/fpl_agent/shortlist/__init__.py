"""Grounded transfer-target Shortlist cards and owner Swipes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import TIME_BUDGET_NOTICE, LlmUnavailable, Router
from fpl_agent.plan import Team
from fpl_agent.shortlist.dataset import PlayerDataset, fit_to_play
from fpl_agent.shortlist.store import Swipe as Swipe
from fpl_agent.shortlist.store import list_swipes as list_swipes
from fpl_agent.snapshot import Snapshot

if TYPE_CHECKING:
    from fpl_agent.workflow.preferences import Preferences

ReactionKind = Literal["accept", "reject", "skip", "lock", "start", "no_preference"]
REASON_NODE = "shortlist_reasons"
MAX_CARDS = 10  # spec C1, bench cards included (A2)
CODE_TARGETS = 8  # spec R4: code's top transfer targets by projected gain
PICKED_BY_CODE = "Picked by code"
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
    dataset: PlayerDataset,
    reasoner: Callable[[dict[str, object]], str] | None = None,
) -> list[dict[str, object]]:
    """Code's own Shortlist (spec R4): the top transfer targets in the Candidate pool by
    projected gain, then owned bench players worth starting, at most `MAX_CARDS` in all. No
    position is guaranteed a card, and fewer than five are shown rather than padding the list.
    Locked players are already in the Plan, so they are never cards."""
    elements = {int(p["id"]): p for p in snap.bootstrap["elements"]}
    teams = {t["id"]: t for t in snap.bootstrap["teams"]}
    targets = sorted(
        (r for r in dataset.pool() if (r["projected_gain"] or 0) > 0),
        key=lambda r: (-r["projected_gain"], r["player_id"]),
    )[:CODE_TARGETS]
    bench = sorted(
        (r for r in dataset.rows if _worth_starting(r)),
        key=lambda r: (-r["proj_gw_1"], r["player_id"]),
    )
    horizon = sum(1 for c in dataset.columns if c.name.startswith("proj_gw_"))
    cards: list[dict[str, object]] = []
    for row in [*targets, *bench][:MAX_CARDS]:
        p = elements[int(row["player_id"])]
        category = "bench" if row["owned"] else "transfer"
        form = float(p.get("form") or 0)
        if category == "transfer":
            reason = (
                f"Projected {row['projected_gain']:+g} points over {row['replaces_name']} "
                f"across the next {horizon} Gameweeks."
            )
        else:
            reason = f"Projected {row['proj_gw_1']:g} points next Gameweek; consider starting him."
        card: dict[str, object] = {
            "player_id": p["id"],
            "name": p["web_name"],
            "team": teams[p["team"]]["short_name"],
            "position": p["element_type"],
            "price": p["now_cost"] / 10,
            "form": form,
            "xgi": float(p.get("expected_goal_involvements") or 0),
            "availability": p.get("news")
            or ("Available" if p.get("status") == "a" else p.get("status", "Unknown")),
            "fixtures": _next_fixtures(snap, p, teams) if category == "transfer" else [],
            "projected_gain": row["projected_gain"],
            "replaces_id": row["replaces_id"],
            "replaces_name": row["replaces_name"],
            "reason": reason,
            "category": category,
            "picked_by": "code",
            "label": PICKED_BY_CODE,
        }
        card["reason"] = _reason(snap, card, reason, reasoner)
        cards.append(card)
    return cards


def _worth_starting(row: dict[str, Any]) -> bool:
    """An owned bench player who is fit to play and projected to score next Gameweek."""
    return (
        row["owned"] is True
        and row["in_starting_xi"] is False
        and not row["locked"]
        and fit_to_play(row["status"], row["chance_of_playing"])
        and row["proj_gw_1"] > 0
    )


def _next_fixtures(
    snap: Snapshot, p: dict[str, object], teams: dict[object, dict[str, object]]
) -> list[dict[str, object]]:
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
    return fixtures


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
    if not isinstance(proposed, str) or _reason_problems(proposed, snap, card):
        return fallback
    return proposed


def _reason_problems(reason: str, snap: Snapshot, card: dict[str, object]) -> list[str]:
    return check_grounding(
        reason,
        snap,
        allowed_numbers=[float(str(card[k])) for k in ("price", "form", "xgi")],
        allowed_names=[str(card["name"]), str(card["team"]), "xGI"],
    )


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
        return cards, TIME_BUDGET_NOTICE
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
            issues.extend(_reason_problems(reason, snap, card))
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
