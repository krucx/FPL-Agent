"""Chip types. Window dates, counts and names come from the FPL API; only the set of chips the
agent knows how to judge is fixed here (the semantics of each chip, not a season rule)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SUPPORTED = ("wildcard", "freehit", "bboost", "3xc")
LABELS = {
    "wildcard": "Wildcard",
    "freehit": "Free Hit",
    "bboost": "Bench Boost",
    "3xc": "Triple Captain",
}
# Chips that change the squad: activated on the Transfers page, before any transfer.
TRANSFER_CHIPS = frozenset({"wildcard", "freehit"})

SlotStatus = Literal["available", "used", "upcoming", "expired"]
Action = Literal["play", "hold", "unsupported"]


def label(name: str) -> str:
    return LABELS.get(name, name.replace("_", " ").replace("-", " ").title())


@dataclass(frozen=True)
class UsedChip:
    """A chip the owner has played: its API name and the Gameweek it was played in."""

    name: str
    event: int


@dataclass(frozen=True)
class ChipSlot:
    """One API chip window, with its availability and usage for the current Gameweek."""

    name: str
    label: str
    start: int
    stop: int
    number: int  # uses the API allows in this window
    remaining: int
    status: SlotStatus
    used_event: int | None
    icon_key: str
    supported: bool


@dataclass(frozen=True)
class ChipAdvice:
    name: str
    label: str
    action: Action
    gameweek: int
    reason: str
    value: float | None  # the projected points the reason is built on
    window_start: int
    window_stop: int


@dataclass(frozen=True)
class ChipScheduleEntry:
    name: str
    label: str
    gameweek: int
    value: float | None
    reason: str
    provisional: bool
    use_it_or_lose_it: bool
    window_start: int
    window_stop: int
    moved_for_clash: bool = False


@dataclass(frozen=True)
class ChipVerdict:
    action: Literal["play now", "hold", "use it or lose it"]
    reason: str


@dataclass(frozen=True)
class ChipReport:
    slots: tuple[ChipSlot, ...]
    advice: tuple[ChipAdvice, ...]
    recommended: ChipAdvice | None
    warnings: tuple[str, ...]
    schedule: tuple[ChipScheduleEntry, ...] = ()
    verdict: ChipVerdict | None = None


@dataclass(frozen=True)
class ChipRules:
    """Thresholds of the recommendation heuristics, in projected points or player counts."""

    bench_boost_min_points: float = 12.0  # bench projection worth spending a Bench Boost on
    triple_captain_min_points: float = 9.0  # captain projection worth a Triple Captain
    free_hit_min_holes: int = 3  # starting slots with no playable player that justify a Free Hit
    wildcard_min_unhealthy: int = 4  # squad players unlikely to play that justify a Wildcard
    unhealthy_below: float = 0.75  # chance of playing under this counts as unhealthy
    expiry_warning_gws: int = 2  # warn when a held chip's window ends within this many GWs
    horizon: int = 5
