"""De-duplicate concurrent reads: callers asking for one resource while it is being fetched
share that fetch. Nothing is kept afterwards, so the next caller reads it again."""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import Generic, TypeVar

T = TypeVar("T")


class SingleFlight(Generic[T]):  # noqa: UP046 - Python 3.11
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: dict[Hashable, Future[T]] = {}

    def run(self, key: Hashable, fetch: Callable[[], T]) -> T:
        with self._lock:
            running = self._running.get(key)
            if running is None:
                future: Future[T] = Future()
                self._running[key] = future
        if running is not None:
            return running.result()
        try:
            future.set_result(fetch())
        except BaseException as error:
            future.set_exception(error)
        finally:
            with self._lock:
                del self._running[key]
        return future.result()
