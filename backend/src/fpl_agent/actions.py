"""Owner actions that take more than a moment, and the steps they are on.

A request such as Confirm Approval or Apply reports each real step here while it works, and
`GET /api/actions/{kind}` reads it back. The page polls it while its own request is in flight,
and reads it again when the owner comes back to the page, so progress survives navigating
away. Only the latest action of each kind is kept, in memory: a restart ends the request too.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal, TypedDict

ActionKind = Literal["approve", "apply", "llm-check"]
KINDS: tuple[ActionKind, ...] = ("approve", "apply", "llm-check")
Status = Literal["running", "succeeded", "failed"]


class ActionView(TypedDict):
    kind: str
    title: str
    status: Status
    # The step being worked on now; the last one reached when the action ended.
    step: str
    completed: list[str]
    # Completed steps out of the total. 100 is kept for success.
    percent: int
    message: str | None
    started_at: str
    finished_at: str | None


class ActionBusy(Exception):
    """The same action is already running; a second press is refused, not queued."""


class ActionProgress:
    """What the running action reports. `step` starts the next step and completes the last."""

    def __init__(self, view: ActionView, total: int, lock: threading.Lock) -> None:
        self._view, self._total, self._lock = view, max(1, total), lock

    def step(self, text: str) -> None:
        with self._lock:
            if self._view["step"]:
                self._view["completed"].append(self._view["step"])
            self._view["step"] = text
            self._update_percent()

    def complete(self, text: str) -> None:
        """Mark one of several parts done that finish in any order (they share one step)."""
        with self._lock:
            self._view["completed"].append(text)
            self._update_percent()

    def _update_percent(self) -> None:
        done = len(self._view["completed"])
        self._view["percent"] = min(99, done * 100 // self._total)

    def _end(self, status: Status, message: str | None, now: datetime) -> None:
        with self._lock:
            step = self._view["step"]
            if status == "succeeded" and step and step not in self._view["completed"]:
                self._view["completed"].append(step)
            self._view["status"] = status
            self._view["message"] = message
            self._view["finished_at"] = now.isoformat()
            if status == "succeeded":
                self._view["percent"] = 100


class ActionTracker:
    def __init__(self, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._actions: dict[str, ActionView] = {}

    def get(self, kind: str) -> ActionView | None:
        with self._lock:
            view = self._actions.get(kind)
            return None if view is None else {**view, "completed": list(view["completed"])}

    @contextmanager
    def track(
        self,
        kind: ActionKind,
        *,
        title: str,
        total: int,
        message: Callable[[BaseException], str] = lambda error: str(error),
    ) -> Iterator[ActionProgress]:
        """Run one action. An exception marks it failed with `message(error)` and propagates."""
        with self._lock:
            current = self._actions.get(kind)
            if current is not None and current["status"] == "running":
                raise ActionBusy(f"{current['title']} is already in progress.")
            view: ActionView = {
                "kind": kind,
                "title": title,
                "status": "running",
                "step": "",
                "completed": [],
                "percent": 0,
                "message": None,
                "started_at": self._now().isoformat(),
                "finished_at": None,
            }
            self._actions[kind] = view
        progress = ActionProgress(view, total, self._lock)
        try:
            yield progress
        except BaseException as error:
            text = message(error) or "It stopped unexpectedly."
            progress._end("failed", text, self._now())
            raise
        progress._end("succeeded", None, self._now())
