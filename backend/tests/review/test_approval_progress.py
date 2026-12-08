"""Confirm Approval stays quick and shows what it is doing (#175).

Approval reads FPL's current data once, never inside the review or Apply locks, and reports
each step through /api/actions/approve so the page can show it, also after navigating away.
"""

from __future__ import annotations

import copy
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_approval_apply import TEST_NOW, FakeAccount, players, write_data

from fpl_agent.api import create_app
from fpl_agent.applier import PlanApplier
from fpl_agent.fpl_client import FplClient
from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow.graph import live_snapshot
from plan_helpers import OWNED_IDS
from run_support import finish_run


class GatedSnapshots:
    """FPL's current data; can hold a read until the test releases it."""

    def __init__(self, data_dir: Path) -> None:
        self._store = SnapshotStore(data_dir)
        self.hold = False
        self.held = threading.Event()
        self.release = threading.Event()

    def __call__(self):
        if self.hold:
            self.held.set()
            assert self.release.wait(5), "the test never released the FPL read"
        return self._store.latest()


def make_client(tmp_path: Path) -> tuple[TestClient, GatedSnapshots]:
    write_data(tmp_path, players())
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    snapshots = GatedSnapshots(tmp_path)
    app = create_app(
        tmp_path,
        now=lambda: TEST_NOW,
        fetch_snapshot=snapshots,
        plan_applier=PlanApplier(FakeAccount(players()), dry_run=False),  # type: ignore[arg-type]
    )
    return TestClient(app, base_url="http://localhost"), snapshots


@pytest.mark.parametrize("changed", [False, True])
def test_each_action_makes_exactly_one_live_fpl_read(tmp_path, changed):
    """Confirm Approval and Apply each read FPL once, never from the client's cache (#178),
    whether or not anything changed. Opening either stage reads nothing."""
    write_data(tmp_path, players())
    snap = SnapshotStore(tmp_path).latest()
    finish_run(tmp_path, snap, lambda: TEST_NOW)
    bodies = {path: copy.deepcopy(response.body) for path, response in snap.responses.items()}
    seen: list[str] = []

    def fpl(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json=bodies[request.url.path.removeprefix("/api")])

    fpl_client = FplClient(
        transport=httpx.MockTransport(fpl),
        monotonic=lambda: 0.0,  # no cached response ever expires
        sleep=lambda _s: None,
        wall_clock=lambda: TEST_NOW,
    )
    snapshots = live_snapshot(fpl_client, now=lambda: TEST_NOW)
    app = create_app(
        tmp_path,
        now=lambda: TEST_NOW,
        fetch_snapshot=snapshots,
        plan_applier=PlanApplier(FakeAccount(players()), dry_run=False),  # type: ignore[arg-type]
    )
    client = TestClient(app, base_url="http://localhost")
    snapshots()  # fill the cache, as any other read would
    seen.clear()
    pid = client.get("/api/review").json()["plan"]["id"]
    assert seen == []
    once = ["/api/bootstrap-static/", "/api/fixtures/"]

    def reprice() -> None:
        elements = bodies["/bootstrap-static/"]["elements"]
        next(p for p in elements if p["id"] == OWNED_IDS[-1])["now_cost"] += 1

    def act(path: str, **body: object) -> int:
        seen.clear()
        response = client.post(path, json=body or None)
        assert sorted(seen) == once, (path, response.text)
        return response.status_code

    if changed:
        reprice()
        assert act(f"/api/plans/{pid}/approve") == 409
        pid = client.get("/api/review").json()["plan"]["id"]
    assert act(f"/api/plans/{pid}/approve") == 200
    seen.clear()
    assert client.get("/api/apply").json()["valid"] is True and seen == []
    if changed:
        reprice()
    assert act("/api/apply/confirm", plan_id=pid, confirm=True) == (409 if changed else 200)
    # What an action read is kept for everyone else.
    seen.clear()
    snapshots()
    assert seen == []


def test_confirm_approval_reports_its_steps_and_blocks_nothing_else(tmp_path):
    client, snapshots = make_client(tmp_path)
    pid = client.get("/api/review").json()["plan"]["id"]
    snapshots.hold = True
    result: dict = {}
    worker = threading.Thread(
        target=lambda: result.update(response=client.post(f"/api/plans/{pid}/approve"))
    )
    worker.start()
    try:
        assert snapshots.held.wait(5)
        running = client.get("/api/actions/approve").json()
        twice = client.post(f"/api/plans/{pid}/approve")
        started = time.monotonic()
        apply_view = client.get("/api/apply")
        latest = client.get("/api/runs/latest")
        waited = time.monotonic() - started
    finally:
        snapshots.release.set()
        worker.join(10)

    assert running["status"] == "running" and running["step"].startswith("Reading FPL")
    assert running["percent"] < 100
    assert twice.status_code == 409 and "already" in twice.json()["detail"]
    # The Apply lock is not held while FPL is read: other requests answer straight away.
    assert apply_view.status_code == 404 and latest.status_code == 200 and waited < 2
    assert result["response"].status_code == 200
    done = client.get("/api/actions/approve").json()
    assert done["status"] == "succeeded" and done["percent"] == 100
    assert done["completed"][-1] == "Saving the approved Plan…"


def test_a_refused_approval_is_reported_as_failed_with_its_reason(tmp_path):
    client, _snapshots = make_client(tmp_path)
    pid = client.get("/api/review").json()["plan"]["id"]

    response = client.post(f"/api/plans/{pid}/approve", json={"play_chip": True})

    assert response.status_code == 422
    failed = client.get("/api/actions/approve").json()
    assert failed["status"] == "failed" and "chip" in failed["message"]


def test_no_action_has_run_yet(tmp_path):
    client, _snapshots = make_client(tmp_path)

    assert client.get("/api/actions/approve").status_code == 404
    assert client.get("/api/actions/unknown").status_code == 404


def test_apply_reports_writing_and_reading_back_as_steps(tmp_path):
    client, _snapshots = make_client(tmp_path)
    pid = client.get("/api/review").json()["plan"]["id"]
    client.post(f"/api/plans/{pid}/approve")

    body = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True}).json()

    assert body["phase"] == "verified"
    done = client.get("/api/actions/apply").json()
    assert done["status"] == "succeeded" and done["title"] == "Applying to FPL"
    assert done["completed"] == [
        "Checking the approved Plan is still current…",
        "Recording the attempt before writing…",
        "Writing to FPL, then reading your team back…",
        "Saving the result…",
    ]


def test_a_refused_apply_says_why_and_what_to_do(tmp_path):
    write_data(tmp_path, players())
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    app = create_app(
        tmp_path,
        now=lambda: TEST_NOW,
        fetch_snapshot=lambda: SnapshotStore(tmp_path).latest(),
        plan_applier=PlanApplier(FakeAccount(players()), dry_run=True),  # type: ignore[arg-type]
    )
    client = TestClient(app, base_url="http://localhost")
    pid = client.get("/api/review").json()["plan"]["id"]
    client.post(f"/api/plans/{pid}/approve")

    refused = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    failed = client.get("/api/actions/apply").json()
    check = client.post("/api/apply/check", json={"plan_id": pid})

    assert refused.status_code == 409
    assert failed["status"] == "failed" and failed["message"].startswith("Dry run is on")
    assert check.status_code == 200
    progress = client.get("/api/actions/apply").json()
    assert progress["title"] == "Checking FPL" and progress["status"] == "succeeded"
    assert progress["completed"][0] == "Reading your team back from FPL…"
