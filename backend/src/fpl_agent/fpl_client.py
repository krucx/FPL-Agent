"""Read-only FPL client: public GET endpoints only, cached and rate limited.

Never sends credentials; signed-in endpoints belong to the applier module, not here.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from opentelemetry import trace

BASE_URL = "https://fantasy.premierleague.com/api"

# The public endpoints the spec (section 5) lists. Anything else is refused.
_ALLOWED = [
    re.compile(p)
    for p in (
        r"^/bootstrap-static/$",
        r"^/fixtures/$",
        r"^/element-summary/\d+/$",
        r"^/event/\d+/live/$",
        r"^/entry/\d+/$",
        r"^/entry/\d+/history/$",
        r"^/entry/\d+/transfers/$",
        r"^/entry/\d+/event/\d+/picks/$",
        r"^/entry/\d+/transfers/$",
    )
]


class FplApiError(Exception):
    """The FPL API could not be read."""


@dataclass(frozen=True)
class FplResponse:
    path: str
    fetched_at: datetime
    body: Any


class FplClient:
    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        cache_ttl_s: float = 60.0,
        min_interval_s: float = 1.0,
        timeout_s: float = 20.0,
        transport: httpx.BaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            timeout=timeout_s,
            transport=transport,
            headers={"User-Agent": "fpl-agent (personal, read-only)"},
        )
        self._ttl = cache_ttl_s
        self._interval = min_interval_s
        self._monotonic = monotonic
        self._sleep = sleep
        self._wall = wall_clock
        self._cache: dict[str, tuple[float, FplResponse]] = {}
        self._last_request: float | None = None
        # One request at a time: concurrent readers of the same path then share the cached body.
        self._lock = threading.Lock()
        self._tracer = trace.get_tracer("fpl_agent.fpl_client")

    def set_tracer(self, tracer: trace.Tracer) -> None:
        self._tracer = tracer

    def get(self, path: str) -> FplResponse:
        if not any(p.match(path) for p in _ALLOWED):
            raise ValueError(f"path not allowed for the read-only client: {path}")
        with self._lock:
            return self._get(path)

    def _get(self, path: str) -> FplResponse:
        hit = self._cache.get(path)
        if hit and self._monotonic() - hit[0] < self._ttl:
            return hit[1]
        self._wait_turn()
        with self._tracer.start_as_current_span("fpl.request") as span:
            span.set_attribute("http.path", path)
            try:
                r = self._http.get(path)
            except httpx.HTTPError as e:
                raise FplApiError(f"FPL API unreachable: {type(e).__name__}") from e
            span.set_attribute("http.status_code", r.status_code)
            if r.status_code != 200:
                raise FplApiError(f"FPL API returned {r.status_code} for {path}")
            try:
                body = r.json()
            except ValueError as e:
                raise FplApiError(f"FPL API returned invalid JSON for {path}") from e
        resp = FplResponse(path, self._wall(), body)
        self._cache[path] = (self._monotonic(), resp)
        return resp

    def _wait_turn(self) -> None:
        now = self._monotonic()
        if self._last_request is not None:
            wait = self._interval - (now - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._monotonic()
