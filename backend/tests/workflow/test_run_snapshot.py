"""One FPL read per Run (#178): Data fetches everything, later stages and revisits reuse it."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from test_sign_in import NOW, FakeFpl, start
from wf_support import (
    GOOD_EXPLANATION,
    NO_OPINION,
    league_snapshot,
    reply,
    router_factory,
)

from fpl_agent.fpl_client import FplApiError, FplRateLimited
from fpl_agent.workflow.service import WorkflowService


def reads(fpl: FakeFpl, ending: str) -> int:
    return sum(path.endswith(ending) for _method, path in fpl.requests)


def finish(client, run_id: str) -> dict:
    client.post(f"/api/runs/{run_id}/strategy", json={}).raise_for_status()
    client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).raise_for_status()
    return dict(client.get(f"/api/runs/{run_id}").json())


def test_a_run_reads_the_team_and_fpl_data_once_from_start_to_plan(tmp_path: Path) -> None:
    fpl = FakeFpl()
    client = fpl.client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    svc.workflow._router_factory = router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)])

    run = finish(client, start(client)["run_id"])

    assert run["status"] == "done" and run["plan"], run["failure"]
    assert run["chip_report"] is not None
    assert (reads(fpl, "/my-team/7/"), reads(fpl, "/history/"), fpl.snapshot_reads) == (1, 1, 1)


@pytest.mark.parametrize(
    "error, reason",
    [
        (FplApiError("FPL API unreachable: ConnectError"), "FPL is unavailable."),
        (FplRateLimited("/fixtures/", 40), "FPL is limiting requests."),
    ],
)
def test_fpl_errors_pause_the_run_at_data_with_the_steps_to_continue(
    tmp_path: Path, error: Exception, reason: str
) -> None:
    fpl = FakeFpl()
    client = fpl.client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    sleeps: list[float] = []
    svc.workflow._sleep = sleeps.append
    svc.workflow._delay = 5
    down = [error]

    def fetch_snapshot():
        if down:
            raise down[0]
        return league_snapshot()

    svc.workflow._fetch_snapshot = fetch_snapshot

    run = start(client)

    assert (run["status"], run["stage"], run["stages"]["data"]) == ("paused", "data", "waiting")
    assert run["failure"] is None and run["plan"] is None
    # A rate limit is retried no sooner than FPL asked.
    assert sleeps == ([40, 40] if isinstance(error, FplRateLimited) else [5, 5])
    [progress] = client.get("/api/workflow/progress").json()
    assert progress["pause"]["reason"] == reason
    assert progress["pause"]["steps"] == [
        "Check that the FPL website is up, and wait a few minutes.",
        "Then press Continue in Data.",
    ]
    assert progress["pause"]["action"]["stage"] == "data"
    sources = {s["id"]: s for s in run["sources"]}
    assert sources["fpl"]["status"] == "failed" and "3 tries" in sources["fpl"]["detail"]

    down.clear()
    client.post(f"/api/runs/{run['run_id']}/continue", json={}).raise_for_status()

    resumed = client.get(f"/api/runs/{run['run_id']}").json()
    assert (resumed["stage"], resumed["stages"]["data"]) == ("strategy", "done")


def test_a_team_read_that_keeps_failing_pauses_the_run_at_data(tmp_path: Path) -> None:
    fpl = FakeFpl()
    client = fpl.client(tmp_path)
    fpl.down = True

    run = start(client)

    assert (run["status"], run["stages"]["data"]) == ("paused", "waiting")
    assert {s["id"]: s["status"] for s in run["sources"]}["team"] == "failed"
    fpl.down = False
    client.post(f"/api/runs/{run['run_id']}/continue", json={}).raise_for_status()
    assert client.get(f"/api/runs/{run['run_id']}").json()["stages"]["data"] == "done"


def test_a_swipe_changed_hours_later_recomputes_the_plan_on_the_runs_snapshot(
    tmp_path: Path,
) -> None:
    fpl = FakeFpl()
    client = fpl.client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    svc.workflow._router_factory = router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)])
    run = finish(client, start(client)["run_id"])
    card = run["shortlist"][0]["player_id"]
    svc.workflow._now = lambda: NOW + timedelta(hours=3)

    response = client.put(
        f"/api/runs/{run['run_id']}/swipes",
        json={"reactions": [{"player_id": card, "kind": "reject"}]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["plan"] and fpl.snapshot_reads == 1
