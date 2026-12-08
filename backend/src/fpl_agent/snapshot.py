"""A Snapshot: the raw FPL responses a Run used, with timestamps and the GW number."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplClient, FplResponse
from fpl_agent.prior import PlayerPrior
from fpl_agent.rules import SeasonRules, gameweek_window

PATHS = ("/bootstrap-static/", "/fixtures/")
DEFAULT_MAX_AGE = timedelta(hours=1)
MAX_SKEW = timedelta(minutes=10)


class StaleSnapshotError(Exception):
    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class GameweekNotOpenError(StaleSnapshotError):
    """FPL still lists the Gameweek in play as next after its Deadline: it has not opened the
    following one yet. Not a failure; FPL catches up within minutes, so callers retry."""

    def __init__(self, gameweek: int | None) -> None:
        self.gameweek = gameweek
        super().__init__([not_open_message(gameweek)])


def not_open_message(gameweek: int | None) -> str:
    if gameweek is None:
        return "FPL has not opened the next Gameweek yet"
    return f"FPL has not opened Gameweek {gameweek} yet"


def check_open(snap: Snapshot, *, now: datetime) -> None:
    """Raise GameweekNotOpenError when FPL has not rolled over past a passed Deadline."""
    window = gameweek_window(snap.bootstrap, now=now)
    if window.opening:
        raise GameweekNotOpenError(window.target)


@dataclass(frozen=True)
class Snapshot:
    gameweek: int
    taken_at: datetime
    responses: dict[str, FplResponse]
    # Early-season priors (FPL previous-season history) for the squad and candidates; empty when
    # none were fetched, in which case projections use this season's figures alone.
    priors: dict[int, PlayerPrior] = field(default_factory=dict)

    def with_priors(self, priors: dict[int, PlayerPrior]) -> Snapshot:
        return replace(self, priors=dict(priors))

    @property
    def bootstrap(self) -> dict[str, Any]:
        return self.responses["/bootstrap-static/"].body  # type: ignore[no-any-return]

    @property
    def fixtures(self) -> list[dict[str, Any]]:
        return self.responses["/fixtures/"].body  # type: ignore[no-any-return]

    @property
    def rules(self) -> SeasonRules:
        return SeasonRules.from_bootstrap(self.bootstrap)


def build_snapshot(
    client: FplClient, *, include_recent_minutes: bool = False, fresh: bool = False
) -> Snapshot:
    """Fetch the responses; raises StaleSnapshotError if they are malformed or have no next GW."""
    responses = {p: client.get(p, fresh=fresh) for p in PATHS}
    try:
        rules = SeasonRules.from_bootstrap(responses["/bootstrap-static/"].body)
    except (KeyError, TypeError) as e:
        raise StaleSnapshotError([f"bootstrap-static is malformed: missing {e}"]) from e
    if rules.next_gameweek is None:
        raise StaleSnapshotError(["no next Gameweek in the FPL data"])
    if include_recent_minutes:
        prior_gameweeks = sorted(
            int(event["id"])
            for event in responses["/bootstrap-static/"].body["events"]
            if event.get("finished")
            and event.get("data_checked", True)
            and int(event["id"]) < rules.next_gameweek
        )[-5:]
        for gameweek in prior_gameweeks:
            path = f"/event/{gameweek}/live/"
            responses[path] = client.get(path, fresh=fresh)
    taken = max(r.fetched_at for r in responses.values())
    return Snapshot(rules.next_gameweek, taken, responses)


def validate(snap: Snapshot, *, now: datetime, max_age: timedelta = DEFAULT_MAX_AGE) -> list[str]:
    """Reasons the Snapshot must not be used; empty when it is current and consistent."""
    problems: list[str] = []
    boot = snap.bootstrap
    for key in ("events", "game_settings", "chips"):
        if key not in boot:
            problems.append(f"bootstrap-static is missing {key}")
    if problems:
        return problems
    rules = snap.rules
    if rules.next_gameweek is None or rules.next_deadline is None:
        return ["no next Gameweek in the FPL data"]
    if snap.gameweek != rules.next_gameweek:
        problems.append(
            f"Gameweek mismatch: snapshot says {snap.gameweek}, "
            f"FPL data says next is {rules.next_gameweek}"
        )
    window = gameweek_window(boot, now=now)
    if window.opening:
        problems.append(not_open_message(window.target))
    if not any(f.get("event") == rules.next_gameweek for f in snap.fixtures):
        problems.append(f"fixtures contain no matches for Gameweek {rules.next_gameweek}")
    stamps = [r.fetched_at for r in snap.responses.values()]
    for path, r in snap.responses.items():
        if now - r.fetched_at > max_age:
            problems.append(f"{path} data is older than {max_age}")
    if max(stamps) - min(stamps) > MAX_SKEW:
        problems.append("response timestamps are too far apart to be one consistent view")
    return problems


class SnapshotStore:
    def __init__(self, root: Path, *, retain_gameweeks: int = 5) -> None:
        if retain_gameweeks < 1:
            raise ValueError("retain_gameweeks must be at least 1")
        self._dir = Path(root) / "snapshots"
        self._retain = retain_gameweeks

    def save(self, snap: Snapshot) -> Path:
        gw_dir = self._dir / f"gw{snap.gameweek:02d}"
        gw_dir.mkdir(parents=True, exist_ok=True)
        path = gw_dir / f"{snap.taken_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        doc = {
            "gameweek": snap.gameweek,
            "taken_at": snap.taken_at.isoformat(),
            "responses": {
                p: {"fetched_at": r.fetched_at.isoformat(), "body": r.body}
                for p, r in snap.responses.items()
            },
        }
        if snap.priors:
            doc["priors"] = {str(pid): prior.to_doc() for pid, prior in snap.priors.items()}
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(doc))
        os.replace(tmp, path)
        self._prune()
        return path

    def gameweeks(self) -> list[int]:
        if not self._dir.exists():
            return []
        return sorted(int(d.name[2:]) for d in self._dir.glob("gw*") if d.is_dir())

    def paths(self, gameweek: int) -> list[Path]:
        return sorted((self._dir / f"gw{gameweek:02d}").glob("*.json"))

    def latest(self) -> Snapshot | None:
        gws = self.gameweeks()
        paths = self.paths(gws[-1]) if gws else []
        return self.load(paths[-1]) if paths else None

    def _prune(self) -> None:
        for gw in self.gameweeks()[: -self._retain]:
            for p in self.paths(gw):
                p.unlink()
            (self._dir / f"gw{gw:02d}").rmdir()

    @staticmethod
    def load(path: Path) -> Snapshot:
        doc = json.loads(path.read_text())
        return Snapshot(
            doc["gameweek"],
            datetime.fromisoformat(doc["taken_at"]),
            {
                p: FplResponse(p, datetime.fromisoformat(r["fetched_at"]), r["body"])
                for p, r in doc["responses"].items()
            },
            {int(pid): PlayerPrior.from_doc(d) for pid, d in doc.get("priors", {}).items()},
        )
