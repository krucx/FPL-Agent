from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fpl_agent.fpl_client import FplResponse
from fpl_agent.llm.backends import BackendResult
from fpl_agent.snapshot import Snapshot

FIXTURES = Path(__file__).parent.parent / "fixtures"


def load(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def snap() -> Snapshot:
    t = datetime(2026, 12, 4, 11, 0, tzinfo=UTC)
    return Snapshot(
        14,
        t,
        {
            "/bootstrap-static/": FplResponse(
                "/bootstrap-static/", t, load("bootstrap-static.json")
            ),
            "/fixtures/": FplResponse("/fixtures/", t, load("fixtures.json")),
        },
    )


class FakeBackend:
    """Scripted backend: each item is a BackendResult or an exception to raise."""

    def __init__(self, name: str, script: list[object]) -> None:
        self.name = name
        self.script = list(script)
        self.calls: list[dict[str, object]] = []

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, object] | None,
        model: str | None,
        web_search: bool = False,
    ) -> BackendResult:
        self.calls.append(
            {
                "prompt": prompt,
                "system": system,
                "schema": schema,
                "model": model,
                "web_search": web_search,
            }
        )
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, BackendResult)
        return item


@pytest.fixture
def fake() -> Callable[..., FakeBackend]:
    return FakeBackend
