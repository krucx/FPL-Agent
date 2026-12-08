"""What the agent recommended, what the owner approved and what the FPL team did (code only).

The agent's recommendation is the Run's Plan; the owner's Approval may differ from it through
Plan edits; the actual choices are FPL's picks and transfers for the finished Gameweek.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fpl_agent.chips.model import label

KINDS = ("captain", "vice_captain", "transfers", "chip", "starting_xi")


def recommended_choices(run: Mapping[str, Any] | None) -> dict[str, Any] | None:
    plan = (run or {}).get("plan")
    if not run or not plan:
        return None
    chip = ((run.get("chip_report") or {}).get("recommended") or {}).get("name")
    return {
        "captain": plan.get("captain"),
        "vice_captain": plan.get("vice_captain"),
        "transfers": [(t["out_id"], t["in_id"]) for t in plan.get("transfers", [])],
        "chip": chip,
        "starting_xi": plan.get("starting_xi"),
    }


def approved_choices(approval: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if approval is None:
        return None
    return {
        "captain": approval.get("captain"),
        "vice_captain": approval.get("vice_captain"),
        "transfers": [(pair[0], pair[1]) for pair in approval.get("transfers", [])],
        "chip": approval.get("chip"),
        # Approvals recorded before the XI was logged cannot be compared on it.
        "starting_xi": approval.get("starting_xi"),
    }


def actual_choices(
    picks: Mapping[str, Any], transfers: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    selected = picks.get("picks", [])
    starters = [p["element"] for p in selected if p.get("position", 16) <= 11]
    # FPL reports the team after automatic substitutions: undo them to get the owner's choice.
    for sub in reversed(picks.get("automatic_subs") or []):
        starters = [sub["element_out"] if i == sub["element_in"] else i for i in starters]
    history = picks.get("entry_history", {})
    return {
        "captain": next((p["element"] for p in selected if p.get("is_captain")), None),
        "vice_captain": next((p["element"] for p in selected if p.get("is_vice_captain")), None),
        "transfers": [(t["element_out"], t["element_in"]) for t in transfers],
        "chip": picks.get("active_chip") or history.get("active_chip"),
        "starting_xi": starters,
    }


def compare_choices(
    *,
    recommended: dict[str, Any] | None,
    approved: dict[str, Any] | None,
    actual: dict[str, Any],
    applied: bool,
    names: Mapping[int, str],
) -> dict[str, Any]:
    """Named choices side by side, and which of them differ.

    `changed.approved` is what the owner changed from the recommendation before Approval;
    `changed.actual` is how the FPL team differs from the approved Plan, or from the
    recommendation when nothing was approved.
    """
    reference = approved or recommended
    if approved is not None:
        status = "applied" if applied else "approved_not_applied"
    else:
        status = "not_approved" if recommended is not None else "no_plan"
    return {
        "plan_status": status,
        "recommended": _named(recommended, names),
        "approved": _named(approved, names),
        "actual": _named(actual, names),
        "compared_with": "approved" if approved else "recommended" if recommended else None,
        "changed": {
            "approved": _differences(recommended, approved),
            "actual": _differences(reference, actual),
        },
    }


def _named(choices: dict[str, Any] | None, names: Mapping[int, str]) -> dict[str, Any] | None:
    if choices is None:
        return None

    def name(player_id: int | None) -> str | None:
        return None if player_id is None else names.get(player_id, f"Player {player_id}")

    xi = choices["starting_xi"]
    return {
        "captain": name(choices["captain"]),
        "vice_captain": name(choices["vice_captain"]),
        "transfers": [f"{name(out)} → {name(into)}" for out, into in choices["transfers"]],
        "chip": label(choices["chip"]) if choices["chip"] else None,
        "starting_xi": None if xi is None else [name(player_id) for player_id in xi],
    }


def _differences(before: dict[str, Any] | None, after: dict[str, Any] | None) -> list[str]:
    if before is None or after is None:
        return []
    return [
        kind
        for kind in KINDS
        if not (kind == "starting_xi" and (before[kind] is None or after[kind] is None))
        and _comparable(kind, before[kind]) != _comparable(kind, after[kind])
    ]


def _comparable(kind: str, value: Any) -> Any:
    if kind == "transfers":
        # Net movement: how outs and ins were paired, or a sale bought back, changes nothing.
        outs, ins = {out for out, _ in value}, {into for _, into in value}
        return outs - ins, ins - outs
    if kind == "starting_xi":
        return set(value)
    return value


def projected_points(run: Mapping[str, Any] | None, gameweek: int) -> float | None:
    """The recommended team's Projection for this one Gameweek (a Plan stores the Horizon's)."""
    choices = recommended_choices(run)
    projections = (run or {}).get("projections")
    if choices is None or not projections or not choices["starting_xi"] or not run:
        return None
    ids = list(choices["starting_xi"])
    if choices["chip"] == "bboost":
        ids += run["plan"].get("bench", [])
    if choices["captain"] is not None:
        ids += [choices["captain"]] * (2 if choices["chip"] == "3xc" else 1)
    expected = [projections.get(str(i), {}).get("by_gameweek", {}).get(str(gameweek)) for i in ids]
    if any(value is None for value in expected):
        return None
    return round(sum(float(value) for value in expected if value is not None), 1)
