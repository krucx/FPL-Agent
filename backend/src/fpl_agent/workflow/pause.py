"""Why the current Run is paused and what the owner does about it.

The progress card and the in-app notification both show these words. A Run pauses only for an
owner wait (FPL sign-in, a prior Retrospective, Strategy, Swipes) or an Apply with no FPL
read-back yet.
Commands are written in backticks.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict

from fpl_agent.applier import LOGIN_HINT


class PauseAction(TypedDict):
    label: str
    stage: str  # the Workflow stage that has the button which unblocks the Run


class Pause(TypedDict):
    reason: str
    steps: list[str]
    action: PauseAction


def _pause(reason: str, steps: list[str], label: str, stage: str) -> Pause:
    return {"reason": reason, "steps": steps, "action": {"label": label, "stage": stage}}


LOGIN_STEP = "Run `make fpl-login` in your FPL-Agent folder."
OWNER_WAITS: dict[str, Pause] = {
    "data": _pause(
        "FPL sign-in needed.",
        [LOGIN_STEP, "Then press Continue in Data."],
        "Go to Data",
        "data",
    ),
    "prior_retrospective": _pause(
        "It is waiting for your review of the previous Gameweek.",
        [
            "Read the Retrospective, select Done, then press Continue to Strategy.",
            "Or tick the acknowledgement and press Continue without Retrospective.",
        ],
        "Go to Prior Retrospective",
        "prior_retrospective",
    ),
    "strategy": _pause(
        "It is waiting for your Strategy.",
        ["Check this Gameweek's Strategy, then press Continue with this Strategy."],
        "Go to Strategy",
        "strategy",
    ),
    "swipes": _pause(
        "It is waiting for your Swipes.",
        [
            "Review the Shortlist cards, then press Continue to Plan.",
            "To skip the rest, press Continue with Swipes so far.",
        ],
        "Go to Swipes",
        "swipes",
    ),
}


def apply_pause(checkpoint: Mapping[str, Any]) -> Pause:
    """A write may have reached FPL; only a read-back resolves it."""
    outcome = checkpoint.get("outcome") or {}
    message = str(outcome.get("message", ""))
    check = "Press Check FPL in Apply. Nothing is written again until FPL is read back."
    if outcome.get("status") != "unavailable":
        reason = "Apply stopped before FPL was read back."
        steps = [check]
    elif LOGIN_HINT in message or "sign-in is not configured" in message:
        reason = "FPL sign-in is missing or expired, so FPL cannot be read back."
        steps = [LOGIN_STEP, check]
    else:
        reason = message
        steps = [
            "Check that the FPL website is up.",
            check,
            f"If it still fails, {LOGIN_STEP[0].lower()}{LOGIN_STEP[1:]}",
        ]
    return _pause(reason, steps, "Go to Apply", "apply")


UNKNOWN = _pause(
    "The cause is not recorded.",
    [
        "Restart the app with `make up` in your FPL-Agent folder, so it restores this Run.",
        f"If it is still paused, {LOGIN_STEP[0].lower()}{LOGIN_STEP[1:]}",
        "Then open Data and check each source.",
    ],
    "Go to Data",
    "data",
)
