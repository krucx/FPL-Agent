"""The app as it runs live loads last season's history; one given its own Snapshot does not."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from wf_support import league_snapshot, router_factory

from fpl_agent.api import create_app
from fpl_agent.fpl_client import FplClient
from plan_helpers import TAKEN, team

LAST_SEASON = {"total_points": 150, "minutes": 3000, "season_name": "2025/26"}


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every FPL request, answered offline."""
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"history_past": [LAST_SEASON]})

    def client(**kw: Any) -> FplClient:
        return FplClient(transport=httpx.MockTransport(answer), min_interval_s=0)

    monkeypatch.setattr("fpl_agent.workflow.graph.FplClient", client)
    for module in ("fpl_agent.api.app", "fpl_agent.workflow.service"):
        monkeypatch.setattr(f"{module}.live_snapshot", lambda **_kw: league_snapshot)
    return seen


def data_stage(tmp_path: Path, **kw: Any) -> tuple[dict[str, Any], int]:
    app = create_app(
        tmp_path,
        run_team=lambda _snap: team(),
        router_factory=router_factory([]),
        now=lambda: TAKEN.replace(hour=12),
        **kw,
    )
    workflow = app.state.workflow
    run = workflow.workflow.run()
    assert run.sources, (run.status, run.failure, run.stages)
    row = next(source for source in run.sources if source["id"] == "priors")
    saved = workflow.snapshots.latest()
    assert saved is not None
    return row, len(saved.priors)


@pytest.mark.parametrize("schedule_enabled", [True, False])
def test_the_live_app_loads_the_prior_once(
    tmp_path: Path, requests: list[str], schedule_enabled: bool
) -> None:
    row, players = data_stage(tmp_path, schedule_enabled=schedule_enabled)

    assert (row["status"], row["detail"]) == ("ok", f"{players} players")
    assert players > 0
    assert len(requests) == len(set(requests)) == players


def test_an_app_given_its_own_snapshot_makes_no_prior_requests(
    tmp_path: Path, requests: list[str]
) -> None:
    source: Callable[[], Any] = league_snapshot
    row, players = data_stage(tmp_path, fetch_snapshot=source)

    assert (row["status"], row["detail"], players, requests) == ("disabled", "Off", 0, [])
