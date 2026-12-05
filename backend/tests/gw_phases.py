"""Gameweek 14 into 15 as FPL's events show it at each point around the Deadline.

The recorded bootstrap-static fixture is the "before" view (GW14 is next, Deadline
2026-12-05T11:00Z). The other phases are the same payload with the event flags FPL sets later:
"lagging" is what FPL served from 11:00Z to about 11:33Z on 2026-12-05 (GW14 still listed as
next after its Deadline), "live" is what it served from 11:35Z (GW14 current with
can_manage false, GW15 next with can_enter and can_manage true), and "finished" is after GW14's
final data. Observed read-only on bootstrap-static for #118.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

BEFORE_DEADLINE = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
JUST_AFTER_DEADLINE = datetime(2026, 12, 5, 11, 5, tzinfo=UTC)
DURING_LIVE = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)
AFTER_FINISH = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
GW15_DEADLINE = datetime(2026, 12, 12, 13, 30, tzinfo=UTC)

PHASES = ("before", "lagging", "live", "finished")


def set_phase(events: list[dict[str, Any]], phase: str) -> list[dict[str, Any]]:
    """Set the FPL event flags for GW13/14/15 in place, as FPL shows them in `phase`."""
    assert phase in PHASES
    rolled = phase in ("live", "finished")
    for e in events:
        gw = e["id"]
        e["is_previous"] = gw == (13 if rolled else 12)
        e["is_current"] = gw == (14 if rolled else 13)
        e["is_next"] = gw == (15 if rolled else 14)
        if gw == 13:
            e["finished"] = e["data_checked"] = True
        if gw == 14:
            e["finished"] = e["data_checked"] = phase == "finished"
        e["can_enter"] = e["can_manage"] = bool(e["is_next"])
    return events
