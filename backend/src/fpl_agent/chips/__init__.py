"""The chip planner: reads chips and windows from the Snapshot, tracks used chips, recommends
play or hold from the Horizon Projections. Deterministic; no LLM."""

from fpl_agent.chips.advisor import advise
from fpl_agent.chips.guard import may_auto_apply
from fpl_agent.chips.model import (
    LABELS,
    SUPPORTED,
    TRANSFER_CHIPS,
    ChipAdvice,
    ChipReport,
    ChipRules,
    ChipScheduleEntry,
    ChipSlot,
    ChipVerdict,
    UsedChip,
    label,
)
from fpl_agent.chips.state import build_slots, load_used_chips

__all__ = [
    "LABELS",
    "SUPPORTED",
    "TRANSFER_CHIPS",
    "ChipAdvice",
    "ChipReport",
    "ChipRules",
    "ChipScheduleEntry",
    "ChipSlot",
    "ChipVerdict",
    "UsedChip",
    "advise",
    "build_slots",
    "label",
    "load_used_chips",
    "may_auto_apply",
]
