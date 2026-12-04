"""Inputs and outputs of the Plan. Prices are FPL tenths of a million (62 = 6.2m)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class OwnedPlayer:
    player_id: int
    selling_price: int


@dataclass(frozen=True)
class Team:
    """The owner's current team: 15 players with selling prices, bank and free transfers."""

    players: tuple[OwnedPlayer, ...]
    bank: int
    free_transfers: int


@dataclass(frozen=True)
class PlanRules:
    """Structured rules for the optimiser (from Preferences, Locks, Bans and Swipes)."""

    horizon: int = 5
    locks: frozenset[int] = frozenset()
    bans: frozenset[int] = frozenset()
    accepted: frozenset[int] = frozenset()
    start_preferences: frozenset[int] = frozenset()
    # position id -> (min, max) in the starting XI, narrowing what FPL allows
    formation: dict[int, tuple[int, int]] = field(default_factory=dict)
    hit_cost: int = 4
    hit_margin: float = 3.0  # a Hit must gain this much beyond its cost
    max_hits: int = 1  # per Gameweek
    # Points a rolled (banked) free transfer is worth, so a marginal swap is not made for free.
    free_transfer_value: float = 1.0
    risk_aversion: float = 0.0  # 0 = expected points; higher discounts doubtful players more


@dataclass(frozen=True)
class Transfer:
    out_id: int
    out_name: str
    sell_price: int
    in_id: int
    in_name: str
    buy_price: int
    points_diff: float  # projected points over the Horizon, in minus out


@dataclass(frozen=True)
class Plan:
    gameweek: int
    horizon: int
    transfers: tuple[Transfer, ...]
    starting_xi: tuple[int, ...]  # player ids, GK first then by position
    bench: tuple[int, ...]  # bench order: goalkeeper first
    captain: int
    vice_captain: int
    hits: int
    hit_cost: int  # points deducted, total
    free_transfers_used: int
    free_transfers_next: int  # banked for the following Gameweek
    banking: str  # "roll" (no transfer, free transfer banked) or "use"
    bank_after: int
    projected_points: float  # Horizon points of this Plan, before the Hit
    keep_points: float  # Horizon points of keeping the current team
    net_gain: float  # projected_points - keep_points - hit_cost
    warnings: tuple[str, ...]
    names: dict[int, str]  # id -> name for everyone mentioned


class LocksClashError(Exception):
    """The Locks and Bans cannot all hold; `clashing` names a minimal set that cannot."""

    def __init__(self, clashing: list[str]) -> None:
        self.clashing = clashing
        super().__init__("Locks and Bans clash: " + "; ".join(clashing))
