"""Rules that keep a chip from being played without the owner."""

from __future__ import annotations


def may_auto_apply(*, chip: str | None, hit_cost: int) -> bool:
    """Auto-apply never plays a chip and never takes a Hit (decisions v0.2)."""
    return chip is None and hit_cost == 0
