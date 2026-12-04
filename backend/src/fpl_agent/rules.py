"""Season rules, read from the FPL API payload; nothing here is hard-coded."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Chip:
    name: str
    number: int
    start_event: int
    stop_event: int


@dataclass(frozen=True)
class SeasonRules:
    squad_size: int
    squad_play: int
    team_limit: int
    total_spend: int
    max_extra_free_transfers: int
    chips: tuple[Chip, ...]
    next_gameweek: int | None
    next_deadline: datetime | None

    @classmethod
    def from_bootstrap(cls, data: dict[str, Any]) -> SeasonRules:
        gs = data["game_settings"]
        nxt = next((e for e in data["events"] if e.get("is_next")), None)
        return cls(
            squad_size=gs["squad_squadsize"],
            squad_play=gs["squad_squadplay"],
            team_limit=gs["squad_team_limit"],
            total_spend=gs["squad_total_spend"],
            max_extra_free_transfers=gs["max_extra_free_transfers"],
            chips=tuple(
                Chip(c["name"], c["number"], c["start_event"], c["stop_event"])
                for c in data["chips"]
            ),
            next_gameweek=nxt["id"] if nxt else None,
            next_deadline=_parse(nxt["deadline_time"]) if nxt else None,
        )

    def chips_open_for(self, gameweek: int) -> list[Chip]:
        return [c for c in self.chips if c.start_event <= gameweek <= c.stop_event]


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))
