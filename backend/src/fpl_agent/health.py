"""Health scan: API reachable, next Deadline, chips state. Recorded as a trace."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from opentelemetry import trace

from fpl_agent.fpl_client import FplApiError, FplClient
from fpl_agent.rules import SeasonRules, gameweek_window


@dataclass(frozen=True)
class HealthReport:
    reachable: bool
    next_gameweek: int | None = None
    next_deadline: datetime | None = None
    chips_open: tuple[str, ...] = ()
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.reachable and not self.problems


def scan(client: FplClient, *, now: datetime, tracer: trace.Tracer) -> HealthReport:
    client.set_tracer(tracer)
    with tracer.start_as_current_span("health.scan") as span:
        try:
            boot = client.get("/bootstrap-static/").body
            rules = SeasonRules.from_bootstrap(boot)
        except FplApiError as e:
            span.set_attribute("fpl.reachable", False)
            span.set_attribute("health.ok", False)
            return HealthReport(False, problems=[str(e)])
        except (KeyError, TypeError) as e:
            span.set_attribute("fpl.reachable", True)
            span.set_attribute("health.ok", False)
            return HealthReport(True, problems=[f"bootstrap-static is malformed: missing {e}"])
        problems: list[str] = []
        if rules.next_gameweek is None or rules.next_deadline is None:
            problems.append("no next Gameweek in the FPL data")
            chips: tuple[str, ...] = ()
        else:
            window = gameweek_window(boot, now=now)
            if window.opening:
                target = f"Gameweek {window.target}" if window.target else "the next Gameweek"
                problems.append(f"FPL has not opened {target} yet")
            chips = tuple(c.name for c in rules.chips_open_for(rules.next_gameweek))
            span.set_attribute("fpl.next_gameweek", rules.next_gameweek)
            span.set_attribute("fpl.next_deadline", rules.next_deadline.isoformat())
        span.set_attribute("fpl.reachable", True)
        span.set_attribute("fpl.chips_open", list(chips))
        span.set_attribute("health.ok", not problems)
        return HealthReport(True, rules.next_gameweek, rules.next_deadline, chips, problems)
