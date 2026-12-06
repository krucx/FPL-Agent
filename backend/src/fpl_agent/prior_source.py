"""Fetch and cache previous-season history (`history_past`) for the squad and candidates.

Past seasons never change, so each player's history is cached for good and a warm Run makes no
requests. A cold fetch reports progress. Only the squad and the likeliest candidates are fetched
(assumption A3), not the whole league. A failed fetch leaves that player without a prior: the
projection then uses this season's figures alone, as before.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplClient
from fpl_agent.plan.projections import project
from fpl_agent.snapshot import Snapshot

log = logging.getLogger(__name__)

# The optimiser keeps this many candidates per position from the projections.
TARGETS_PER_POSITION = 25


def select_prior_targets(
    snap: Snapshot, squad_ids: Iterable[int], per_position: int = TARGETS_PER_POSITION
) -> list[int]:
    """The squad plus the top candidates per position by the projection without a prior."""
    raw = project(snap, use_prior=False)
    best: dict[int, list[tuple[float, int]]] = {}
    for p in snap.bootstrap["elements"]:
        best.setdefault(p["element_type"], []).append((-raw[p["id"]].total, p["id"]))
    ids = set(squad_ids)
    for ranked in best.values():
        ids.update(pid for _, pid in sorted(ranked)[:per_position])
    return sorted(ids)


class PriorSource:
    def __init__(self, client: FplClient, cache_dir: Path) -> None:
        self._client = client
        self._dir = Path(cache_dir)

    def history_past(
        self, player_ids: Iterable[int], *, progress: Callable[[int, int], None] | None = None
    ) -> dict[int, list[dict[str, Any]]]:
        """`history_past` per player; progress(done, total) is called only for a cold fetch."""
        ids = sorted(set(player_ids))
        out: dict[int, list[dict[str, Any]]] = {}
        cold: list[int] = []
        for pid in ids:
            cached = self._read(pid)
            if cached is None:
                cold.append(pid)
            else:
                out[pid] = cached
        if progress and cold:
            progress(0, len(cold))
        for done, pid in enumerate(cold, 1):
            try:
                rows = self._client.get(f"/element-summary/{pid}/").body.get("history_past", [])
            except Exception:  # noqa: BLE001 - no prior for this player, never fail the Run
                log.warning("previous-season history unavailable for player %s", pid)
            else:
                self._write(pid, rows)
                out[pid] = rows
            if progress:
                progress(done, len(cold))
        return out

    def _path(self, pid: int) -> Path:
        return self._dir / f"{pid}.json"

    def _read(self, pid: int) -> list[dict[str, Any]] | None:
        try:
            rows = json.loads(self._path(pid).read_text())
        except (OSError, json.JSONDecodeError):
            return None
        return rows if isinstance(rows, list) else None

    def _write(self, pid: int, rows: list[dict[str, Any]]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self._path(pid).with_suffix(".tmp")
        tmp.write_text(json.dumps(rows))
        tmp.chmod(0o600)
        os.replace(tmp, self._path(pid))
