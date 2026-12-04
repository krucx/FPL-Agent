"""The manual-fallback checklist: steps the owner can follow by hand in about 30 seconds."""

from __future__ import annotations

from typing import Any

from fpl_agent.chips import TRANSFER_CHIPS, label

FPL_TRANSFERS_URL = "https://fantasy.premierleague.com/transfers"


def _m(tenths: int) -> str:
    return f"{tenths / 10:.1f}m"


def build_checklist(plan: dict[str, Any]) -> dict[str, Any]:
    """`plan` is the Plan as shown on the review page (see review.view.plan_view)."""
    steps = ["Open the FPL transfers page (the link below) and sign in."]
    chip = plan.get("chip")
    if chip in TRANSFER_CHIPS:
        steps.append(f"Play the {label(chip)} chip on the transfers page before any transfer.")
    for t in plan["transfers"]:
        steps.append(
            f"Transfer out {t['out']['name']} ({_m(t['out']['price'])}) and "
            f"in {t['in']['name']} ({_m(t['in']['price'])})."
        )
    if plan["transfers"]:
        hit = plan["hit_cost"]
        cost = f"this costs a {hit}-point hit" if hit else "no points are deducted"
        steps.append(f"Confirm the transfers; {cost}.")
    if chip and chip not in TRANSFER_CHIPS:
        steps.append(f"Play the {label(chip)} chip on the Pick Team page.")
    steps.append(
        f"Set {plan['captain']['name']} as captain and {plan['vice_captain']['name']} "
        "as vice-captain on the Pick Team page."
    )
    if plan["bench"]:
        order = ", ".join(p["name"] for p in plan["bench"])
        steps.append(f"Set the bench order to: {order}.")
    steps.append("Check the starting XI matches the Plan, then save the team.")
    return {
        "fpl_url": FPL_TRANSFERS_URL,
        "steps": [{"n": i, "text": s} for i, s in enumerate(steps, 1)],
    }
