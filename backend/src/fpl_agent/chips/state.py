"""Which chips are used, and the windows the API lists. This is the seam for sign-in (#12): the
signed-in my-team endpoint will supply `UsedChip`s; until then they come from the team file."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from fpl_agent.chips.model import SUPPORTED, ChipSlot, UsedChip, label
from fpl_agent.rules import Chip


def load_used_chips(path: Path) -> list[UsedChip]:
    """`chips_used` in the team file: [{"name": "wildcard", "event": 5}, ...]; absent means none."""
    try:
        doc = json.loads(path.read_text())
    except FileNotFoundError:
        return []
    try:
        return [UsedChip(str(c["name"]), int(c["event"])) for c in doc.get("chips_used", [])]
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"chips_used needs a name and an event for each chip: {e!r}") from e


def build_slots(chips: Iterable[Chip], used: Iterable[UsedChip], gameweek: int) -> list[ChipSlot]:
    used = list(used)
    slots = []
    for c in chips:
        count = sum(
            1 for u in used if u.name == c.name and c.start_event <= u.event <= c.stop_event
        )
        remaining = max(0, c.number - count)
        used_in_window = [
            u for u in used if u.name == c.name and c.start_event <= u.event <= c.stop_event
        ]
        if remaining == 0:
            status = "used"
        elif c.stop_event < gameweek:
            status = "expired"
        elif c.start_event > gameweek:
            status = "upcoming"
        else:
            status = "available"
        slots.append(
            ChipSlot(
                c.name,
                label(c.name),
                c.start_event,
                c.stop_event,
                c.number,
                remaining,
                status,  # type: ignore[arg-type]
                used_in_window[0].event if used_in_window else None,
                c.name,
                c.name in SUPPORTED,
            )
        )
    return slots
