"""Local, retrying cache for Premier League player photos and club badges."""

from __future__ import annotations

import json
import os
import re
import struct
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from fpl_agent.snapshot import Snapshot

RESOURCE_BASE_URL = "https://resources.premierleague.com"
CLUB_BADGE_SOURCE_VERSION = "premierleague-badges-v1"
PNG = b"\x89PNG\r\n\x1a\n"


def player_photo_prefix(snapshot: Snapshot) -> str:
    """Return the Premier League asset prefix for the Snapshot's season."""
    events = snapshot.bootstrap.get("events", [])
    try:
        deadline = str(events[0]["deadline_time"])
        season_start_year = datetime.fromisoformat(deadline.replace("Z", "+00:00")).year
    except (IndexError, KeyError, TypeError, ValueError):
        return "premierleague"
    return f"premierleague{season_start_year % 100:02d}"


def _valid_png(data: bytes) -> bool:
    if not data.startswith(PNG):
        return False
    offset = len(PNG)
    saw_header = False
    saw_data = False
    while offset + 12 <= len(data):
        size = struct.unpack_from(">I", data, offset)[0]
        end = offset + 12 + size
        if end > len(data):
            return False
        kind = data[offset + 4 : offset + 8]
        payload = data[offset + 8 : offset + 8 + size]
        checksum = struct.unpack_from(">I", data, offset + 8 + size)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != checksum:
            return False
        if kind == b"IHDR" and offset == len(PNG) and size == 13:
            saw_header = True
        if kind == b"IDAT":
            saw_data = True
        if kind == b"IEND":
            return saw_header and saw_data and size == 0 and end == len(data)
        offset = end
    return False


@dataclass(frozen=True)
class WarmResult:
    cached: int
    already_present: int
    without_upstream: int


class ImageCache:
    def __init__(
        self,
        data_dir: Path,
        *,
        get: Callable[..., Any] | None = None,
        workers: int = 4,
        timeout: float = 5,
        attempts: int = 3,
        backoff: float = 0.25,
        delay: float = 0.1,
        negative_ttl: timedelta = timedelta(days=7),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.root = Path(data_dir) / "images"
        self._negative_path = self.root / "negative.json"
        self._player_sources_path = self.root / "player-sources.json"
        self._get, self._workers, self._timeout = get or httpx.get, workers, timeout
        self._attempts, self._backoff, self._delay = attempts, backoff, delay
        self._negative_ttl, self._now = negative_ttl, now
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._rate_lock = threading.Lock()
        self._last_request = 0.0

    def _lock(self, kind: str, code: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault((kind, code), threading.Lock())

    def _path(self, kind: str, code: str) -> Path:
        return self.root / kind / f"{code}.png"

    def get(self, kind: str, code: str) -> bytes | None:
        path = self._path(kind, code)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return None
        if not _valid_png(data):
            path.unlink(missing_ok=True)
            return None
        return data

    def fetch(self, kind: str, code: str, *, player_prefix: str | None = None) -> bool:
        if kind not in {"players", "clubs"} or not re.fullmatch(r"[A-Za-z0-9]+", code):
            return False
        with self._lock(kind, code):
            if self.get(kind, code) is not None:
                return True
            if self._is_negative(kind, code, player_prefix=player_prefix):
                return False
            url_candidates: list[tuple[str | None, str]]
            if kind == "players":
                prefixes = self._player_prefixes(player_prefix)
                remembered = self._player_source(player_prefix, code) if player_prefix else None
                if remembered in prefixes:
                    prefixes.remove(remembered)
                    prefixes.insert(0, remembered)
                url_candidates = [
                    (
                        prefix,
                        f"{RESOURCE_BASE_URL}/{prefix}/photos/players/110x140/{code}.png",
                    )
                    for prefix in prefixes
                ]
            else:
                url_candidates = [
                    (None, f"{RESOURCE_BASE_URL}/premierleague/badges/70/t{code}.png")
                ]
            denied_statuses: list[int] = []
            for source_prefix, url in url_candidates:
                for attempt in range(self._attempts):
                    try:
                        self._polite_wait()
                        response = self._get(url, timeout=self._timeout, follow_redirects=True)
                        status_code = getattr(response, "status_code", 200)
                        if status_code in {403, 404}:
                            denied_statuses.append(status_code)
                            break
                        response.raise_for_status()
                        content = response.content
                        valid_type = response.headers.get("content-type", "").startswith("image/")
                        if not valid_type or not _valid_png(content):
                            if attempt + 1 < self._attempts:
                                time.sleep(self._backoff * (2**attempt))
                            continue
                        self._atomic_write(self._path(kind, code), content)
                        if kind == "players" and player_prefix is not None:
                            assert source_prefix is not None
                            self._remember_player_source(player_prefix, code, source_prefix)
                        self._forget_negative(kind, code)
                        return True
                    except httpx.HTTPError:
                        if attempt + 1 < self._attempts:
                            time.sleep(self._backoff * (2**attempt))
            if denied_statuses:
                self._remember_negative(
                    kind,
                    code,
                    status_code=403 if 403 in denied_statuses else 404,
                    player_prefix=player_prefix,
                )
            return False

    def warm(
        self,
        snapshot: Snapshot,
        *,
        priority_players: list[int] | None = None,
        progress: Callable[[int, int], None] | None = None,
        stop: threading.Event | None = None,
    ) -> WarmResult:
        boot = snapshot.bootstrap
        player_prefix = player_photo_prefix(snapshot)
        clubs = {str(team.get("id")): team.get("code") for team in boot.get("teams", [])}
        priority_order = {
            str(player_id): rank for rank, player_id in enumerate(priority_players or [])
        }
        priority_codes = {
            str(player.get("photo", "")).rsplit(".", 1)[0]: priority_order[str(player.get("id"))]
            for player in boot.get("elements", [])
            if str(player.get("id")) in priority_order
        }
        assets = {
            ("players", str(p.get("photo", "")).rsplit(".", 1)[0]) for p in boot.get("elements", [])
        }
        assets |= {("clubs", str(code)) for code in clubs.values()}
        assets = {(kind, code) for kind, code in assets if re.fullmatch(r"[A-Za-z0-9]+", code)}
        present = sum(self.get(kind, code) is not None for kind, code in assets)
        missing = [(kind, code) for kind, code in assets if self.get(kind, code) is None]
        known_missing = sum(
            self._is_negative(kind, code, player_prefix=player_prefix) for kind, code in missing
        )
        eligible = [
            (kind, code)
            for kind, code in missing
            if not self._is_negative(kind, code, player_prefix=player_prefix)
        ]
        eligible.sort(
            key=lambda asset: (
                priority_codes.get(asset[1], len(priority_order))
                if asset[0] == "players"
                else len(priority_order) + 1,
                0 if asset[0] == "players" else 1,
                asset[1],
            )
        )
        total = len(assets)
        completed = present + known_missing
        if progress:
            progress(completed, total)
        results: list[tuple[tuple[str, str], bool]] = []
        with ThreadPoolExecutor(max_workers=self._workers) as pool:
            futures = {
                pool.submit(self.fetch, *asset, player_prefix=player_prefix): asset
                for asset in eligible
                if stop is None or not stop.is_set()
            }
            for future in as_completed(futures):
                if stop is not None and stop.is_set():
                    pool.shutdown(cancel_futures=True)
                    break
                asset = futures[future]
                results.append((asset, future.result()))
                completed += 1
                if progress:
                    progress(completed, total)
        newly_missing = sum(
            not cached and self._is_negative(*asset, player_prefix=player_prefix)
            for asset, cached in results
        )
        return WarmResult(
            sum(cached for _, cached in results), present, known_missing + newly_missing
        )

    def counts(self, snapshot: Snapshot) -> dict[str, int]:
        """Return the current player-photo cache state for the latest Snapshot.

        Reads the cache listing and the negative entries once; each photo is checked when it
        is served, not here (#182)."""
        photos = {
            str(player.get("photo", "")).rsplit(".", 1)[0]
            for player in snapshot.bootstrap.get("elements", [])
        }
        photos = {code for code in photos if re.fullmatch(r"[A-Za-z0-9]+", code)}
        try:
            with os.scandir(self.root / "players") as listing:
                present = {entry.name.removesuffix(".png") for entry in listing}
        except FileNotFoundError:
            present = set()
        cached = len(photos & present)
        entries = self._negative()
        prefix = player_photo_prefix(snapshot)
        statuses = [
            self._fresh_negative_status(entries.get(f"players/{code}"), "players", prefix)
            for code in photos - present
        ]
        no_photo = statuses.count(404)
        upstream_denied = statuses.count(403)
        return {
            "cached": cached,
            "missing": len(photos) - cached - no_photo - upstream_denied,
            "no_photo": no_photo,
            "upstream_denied": upstream_denied,
            "total": len(photos),
        }

    def _polite_wait(self) -> None:
        with self._rate_lock:
            now = time.monotonic()
            wait = self._delay - (now - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    def _negative(self) -> dict[str, str]:
        try:
            raw = json.loads(self._negative_path.read_text())
            if isinstance(raw, dict):
                return {str(key): str(value) for key, value in raw.items()}
            return {}
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _is_negative(self, kind: str, code: str, *, player_prefix: str | None = None) -> bool:
        stamp = self._negative().get(f"{kind}/{code}")
        return self._fresh_negative_status(stamp, kind, player_prefix) is not None

    def _fresh_negative_status(
        self, stamp: str | None, kind: str, player_prefix: str | None
    ) -> int | None:
        """The remembered upstream status, while it is fresh and for this image source."""
        if not stamp:
            return None
        try:
            status, timestamp, source_version = self._negative_entry(stamp)
            if source_version != self._source_version(kind, player_prefix):
                return None
            if self._now() - datetime.fromisoformat(timestamp) >= self._negative_ttl:
                return None
            return status
        except ValueError:
            return None

    @staticmethod
    def _negative_entry(value: str) -> tuple[int, str, str]:
        parts = value.split("|", 2)
        if len(parts) == 1:
            return 404, parts[0], "legacy"
        if len(parts) == 2:
            return int(parts[0]), parts[1], "legacy"
        return int(parts[0]), parts[1], parts[2]

    @staticmethod
    def _source_version(kind: str, player_prefix: str | None = None) -> str:
        return (
            f"{player_prefix or 'premierleague'}-110x140-v1"
            if kind == "players"
            else CLUB_BADGE_SOURCE_VERSION
        )

    def _remember_negative(
        self,
        kind: str,
        code: str,
        *,
        status_code: int = 404,
        player_prefix: str | None = None,
    ) -> None:
        with self._locks_guard:
            entries = self._negative()
            version = self._source_version(kind, player_prefix)
            entries[f"{kind}/{code}"] = f"{status_code}|{self._now().isoformat()}|{version}"
            self._write_json(entries)

    @staticmethod
    def _player_prefixes(player_prefix: str | None) -> list[str]:
        if player_prefix is None or player_prefix == "premierleague":
            return ["premierleague"]
        match = re.fullmatch(r"premierleague(\d{2})", player_prefix)
        if match is None:
            return [player_prefix, "premierleague"]
        previous_year = (int(match.group(1)) - 1) % 100
        return list(
            dict.fromkeys([player_prefix, f"premierleague{previous_year:02d}", "premierleague"])
        )

    def _player_source(self, player_prefix: str | None, code: str) -> str | None:
        if player_prefix is None:
            return None
        try:
            sources = json.loads(self._player_sources_path.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        if not isinstance(sources, dict):
            return None
        source = sources.get(f"{player_prefix}/{code}")
        return str(source) if source is not None else None

    def _remember_player_source(self, player_prefix: str, code: str, source: str) -> None:
        with self._locks_guard:
            try:
                sources = json.loads(self._player_sources_path.read_text())
            except (FileNotFoundError, json.JSONDecodeError):
                sources = {}
            if not isinstance(sources, dict):
                sources = {}
            sources[f"{player_prefix}/{code}"] = source
            self._atomic_write(self._player_sources_path, json.dumps(sources).encode())

    def _forget_negative(self, kind: str, code: str) -> None:
        with self._locks_guard:
            entries = self._negative()
            if entries.pop(f"{kind}/{code}", None) is not None:
                self._write_json(entries)

    def _write_json(self, value: dict[str, str]) -> None:
        self._negative_path.parent.mkdir(parents=True, exist_ok=True)
        self._atomic_write(self._negative_path, json.dumps(value).encode())

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
