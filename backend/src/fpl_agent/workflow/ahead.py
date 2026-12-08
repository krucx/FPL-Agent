"""Deterministic work done before it is needed (#181).

A prepared result is stored with the inputs it was made from and handed out only for exactly
those inputs, so a changed input can never show stale numbers: the lookup misses and the work
is done again. One result per kind is kept; a newer one replaces it. Nothing here calls the
LLM or reads FPL: callers give it pure computations only.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.trace import Tracer

from fpl_agent.single_flight import SingleFlight

# Inputs settle before the work starts: a screen that has just opened, or a quick run of
# Swipes, is never competing with it.
SETTLE_S = 0.3


@dataclass(frozen=True)
class Job:
    kind: str
    # JSON-able: everything the computation depends on.
    inputs: tuple[Any, ...]
    compute: Callable[[], Any]


class Ahead:
    def __init__(self, tracer: Tracer | None = None) -> None:
        self._tracer = tracer or trace.get_tracer("fpl_agent.workflow")
        self._results: dict[str, tuple[str, Any]] = {}
        self._data = 0  # which Data stage the results belong to
        self._flight: SingleFlight[Any] = SingleFlight()
        self._lock = threading.Lock()
        self._work: Callable[[], tuple[str, list[str]] | None] | None = None
        self._delay: float | None = SETTLE_S
        self._timer: threading.Timer | None = None
        self._generation = 0
        self._ready: tuple[str, list[str]] | None = None

    def schedule(
        self, work: Callable[[], tuple[str, list[str]] | None], *, background: bool = True
    ) -> None:
        """`work` prepares for the current Run and names it and what is now ready."""
        self._work, self._delay = work, SETTLE_S if background else None

    def poke(self) -> None:
        """The Run moved or an input changed: prepare again, off the caller's thread."""
        if self._work is None:
            return
        with self._lock:
            self._generation += 1
            self._ready = None
            generation = self._generation
            if self._timer is not None:
                self._timer.cancel()
            if self._delay is not None:
                self._timer = threading.Timer(self._delay, self._run, (generation,))
                self._timer.daemon = True
                self._timer.start()
        if self._delay is None:
            self._run(generation)

    def discard(self) -> None:
        """New FPL data: nothing prepared before it may be used, even under the same name."""
        with self._lock:
            self._data += 1
            self._ready = None
            self._results.clear()

    def ready(self, run_id: str) -> list[str]:
        """What is prepared for this Run's next step since its inputs last changed."""
        with self._lock:
            return [] if self._ready is None or self._ready[0] != run_id else self._ready[1]

    def prepare(self, job: Job) -> Any:
        key = self._key(job)
        stored = self._results.get(job.kind)
        if stored is not None and stored[0] == key:
            return stored[1]
        return self._compute(job, key)

    def take(self, job: Job) -> tuple[Any, bool]:
        """The job's result, and whether it had already been prepared."""
        key = self._key(job)
        stored = self._results.get(job.kind)
        reused = stored is not None and stored[0] == key
        value = stored[1] if stored is not None and reused else self._compute(job, key)
        trace.get_current_span().set_attribute("prepared.reused", reused)
        if os.getenv("FPL_METRICS_ENABLED") == "1":
            metrics.get_meter("fpl_agent.workflow").create_counter("fpl_prepared_work_total").add(
                1, {"kind": job.kind, "outcome": "reused" if reused else "computed"}
            )
        return value, reused

    def _compute(self, job: Job, key: str) -> Any:
        def compute() -> Any:
            value = job.compute()
            self._results[job.kind] = (key, value)
            return value

        return self._flight.run((job.kind, key), compute)

    def _key(self, job: Job) -> str:
        return f"{self._data}:{json.dumps(job.inputs, sort_keys=True)}"

    def _run(self, generation: int) -> None:
        with self._lock:
            if generation != self._generation or self._work is None:
                return
        started = time.monotonic()
        try:
            with self._tracer.start_as_current_span("workflow.prepare") as span:
                done = self._work()
                if done is not None:
                    span.set_attribute("run.id", done[0])
                    span.set_attribute("prepare.ready", done[1])
        except Exception:  # preparing is optional: the stage does its own work and reports errors
            logging.getLogger(__name__).warning("preparing ahead failed", exc_info=True)
            return
        if os.getenv("FPL_METRICS_ENABLED") == "1":
            metrics.get_meter("fpl_agent.workflow").create_histogram(
                "fpl_prepare_duration_seconds"
            ).record(time.monotonic() - started)
        with self._lock:
            if generation == self._generation:
                self._ready = done
