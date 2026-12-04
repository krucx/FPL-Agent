"""Durable Swipe history shared with the Retrospective workflow."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

SwipeKind = Literal["transfer", "start"]
SwipeDecision = Literal["accept", "reject", "skip", "superlike", "start_pref", "no_pref"]
DEFAULT_DATABASE = Path("data/agent.db")


@dataclass(frozen=True)
class Swipe:
    run_id: str
    gameweek: int
    player_id: int
    kind: SwipeKind
    decision: SwipeDecision
    created_at: str


def list_swipes(gameweek: int, *, db_path: Path = DEFAULT_DATABASE) -> list[Swipe]:
    """Return the saved Swipes for a Gameweek in the order they were recorded."""
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as db:
        rows = db.execute(
            "SELECT run_id, gameweek, player_id, kind, decision, created_at "
            "FROM swipes WHERE gameweek = ? ORDER BY created_at, run_id, player_id",
            (gameweek,),
        ).fetchall()
    return [Swipe(*row) for row in rows]


def save_swipes(
    db_path: Path,
    run_id: str,
    gameweek: int,
    cards: list[dict[str, object]],
    reactions: list[dict[str, object]],
    *,
    now: datetime | None = None,
) -> None:
    """Idempotently save current per-player decisions from one checkpointed Swipe review."""
    by_id = {int(str(card["player_id"])): card for card in cards}
    moment = (now or datetime.now(UTC)).isoformat()
    values = []
    for reaction in reactions:
        player_id = int(str(reaction["player_id"]))
        card = by_id.get(player_id)
        if card is None:
            continue
        kind: SwipeKind = (
            "transfer" if reaction["kind"] == "lock" or card.get("category") != "bench" else "start"
        )
        decision = _decision(str(reaction["kind"]), kind)
        values.append((run_id, gameweek, player_id, kind, decision, moment))
    with sqlite3.connect(db_path) as db:
        # This table represents the final per-player state of a review, not an
        # append-only event log. Empty lists must clear an undone reaction too.
        db.execute("DELETE FROM swipes WHERE run_id = ?", (run_id,))
        db.executemany(
            "INSERT INTO swipes VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(run_id, player_id) DO UPDATE SET "
            "gameweek=excluded.gameweek, kind=excluded.kind, decision=excluded.decision",
            values,
        )


def _decision(kind: str, swipe_kind: SwipeKind) -> SwipeDecision:
    if kind == "lock":
        return "superlike"
    if swipe_kind == "start":
        return {"start": "start_pref", "no_preference": "no_pref", "skip": "skip"}[kind]  # type: ignore[return-value]
    return {"accept": "accept", "reject": "reject", "skip": "skip", "lock": "superlike"}[kind]  # type: ignore[return-value]
