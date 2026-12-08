"""FPL sign-in is the first required source of a Run: without it the Run pauses at Data."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from wf_support import league_snapshot, router_factory

from fpl_agent.applier import FplAccountReader, MissingCredentials
from fpl_agent.workflow.api import WorkflowService, workflow_router
from plan_helpers import team

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
STEPS = ["Run `make fpl-login` in your FPL-Agent folder.", "Then press Continue in Data."]


class FakeFpl:
    """FPL's sign-in and private team endpoints. Only reads and the token exchange exist."""

    def __init__(self, token: str | None = "good") -> None:
        self.token, self.rejected, self.down = token, set[str](), False
        self.requests: list[tuple[str, str]] = []

    # the credential file
    def get(self) -> str:
        if self.token is None:
            raise MissingCredentials("FPL sign-in is missing; run `make fpl-login`")
        return self.token

    def set(self, token: str) -> None:
        self.token = token

    def respond(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if self.down:
            raise httpx.ConnectError("down", request=request)
        if path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        if path == "/token":
            token = dict(httpx.QueryParams(request.content.decode()))["refresh_token"]
            if token == "expired":
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200, json={"access_token": token, "refresh_token": token, "expires_in": 3600}
            )
        if request.headers["X-API-Authorization"].split()[-1] in self.rejected:
            return httpx.Response(403)
        if path.endswith("/me/"):
            return httpx.Response(200, json={"player": {"entry": 7}})
        if path.endswith("/history/"):
            return httpx.Response(200, json={"chips": []})
        owned = team()
        return httpx.Response(
            200,
            json={
                "picks": [
                    {"element": p.player_id, "selling_price": p.selling_price}
                    for p in owned.players
                ],
                "transfers": {"bank": owned.bank, "limit": 1, "made": 0, "cost": 4},
            },
        )

    def client(self, tmp_path: Path) -> TestClient:
        reader = FplAccountReader(
            self,
            authority="https://issuer.test",
            base_url="https://fpl.test/api",
            http=httpx.Client(transport=httpx.MockTransport(self.respond)),
        )
        snap = league_snapshot()
        self.snapshot_reads = 0

        def fetch_snapshot() -> Any:
            self.snapshot_reads += 1
            return snap

        svc = WorkflowService(
            tmp_path,
            fetch_snapshot=fetch_snapshot,
            account_reader=reader,
            router_factory=router_factory([]),
            background=False,
            now=lambda: NOW,
            retry_delay_s=0,
        )
        app = FastAPI()
        app.state.workflow = svc
        app.include_router(workflow_router, prefix="/api")
        return TestClient(app)


def start(client: TestClient) -> dict[str, Any]:
    run_id = client.post("/api/runs").json()["run_id"]
    return dict(client.get(f"/api/runs/{run_id}").json())


def assert_waiting_for_sign_in(client: TestClient, run_id: str) -> None:
    run = client.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["stage"]) == ("paused", "data")
    assert run["stages"] == {
        "data": "waiting",
        "strategy": "pending",
        "swipes": "pending",
        "plan": "pending",
    }
    assert run["plan"] is None and run["failure"] is None and run["finished_at"] is None
    sources = {s["id"]: s["status"] for s in run["sources"]}
    assert sources["team"] == "failed" and sources["fpl"] == "pending"
    [progress] = client.get("/api/workflow/progress").json()
    assert (progress["stage"], progress["status"]) == ("Data", "waiting")
    assert progress["detail"] == "Nothing is running. FPL sign-in needed."
    assert progress["pause"]["steps"] == STEPS
    [notice] = client.get("/api/workflow/notifications").json()
    assert (notice["kind"], notice["pause"]) == ("run_paused", progress["pause"])


def test_a_missing_token_pauses_the_run_at_data_before_anything_is_fetched(
    tmp_path: Path,
) -> None:
    fpl = FakeFpl(token=None)
    client = fpl.client(tmp_path)
    (tmp_path / "team.json").write_text("{}")  # a saved team is never a stand-in

    run = start(client)

    assert_waiting_for_sign_in(client, run["run_id"])
    assert fpl.snapshot_reads == 0


def test_an_expired_token_pauses_the_run_at_data(tmp_path: Path) -> None:
    client = FakeFpl(token="expired").client(tmp_path)

    assert_waiting_for_sign_in(client, start(client)["run_id"])


def test_a_rejected_token_pauses_the_run_at_data(tmp_path: Path) -> None:
    fpl = FakeFpl(token="revoked")
    fpl.rejected.add("revoked")
    client = fpl.client(tmp_path)

    assert_waiting_for_sign_in(client, start(client)["run_id"])


def test_continue_after_signing_in_again_checks_the_token_then_runs_data(tmp_path: Path) -> None:
    fpl = FakeFpl(token="revoked")
    fpl.rejected.add("revoked")
    client = fpl.client(tmp_path)
    run_id = start(client)["run_id"]
    fpl.token = "good"  # make fpl-login

    response = client.post(f"/api/runs/{run_id}/continue", json={})

    assert response.status_code == 200, response.text
    run = client.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["stage"]) == ("paused", "strategy")
    assert run["stages"]["data"] == "done"
    assert {s["id"]: s["status"] for s in run["sources"]}["team"] == "ok"
    assert fpl.snapshot_reads == 1
    # Nothing but reads and the token exchange ever reach FPL.
    assert {method for method, path in fpl.requests if path != "/token"} == {"GET"}


def test_continue_while_sign_in_still_fails_stays_paused_with_the_same_steps(
    tmp_path: Path,
) -> None:
    fpl = FakeFpl(token=None)
    client = fpl.client(tmp_path)
    run_id = start(client)["run_id"]

    for broken in (None, "expired"):
        fpl.token = broken
        response = client.post(f"/api/runs/{run_id}/continue", json={})
        assert response.status_code == 409
        assert "make fpl-login" in response.json()["detail"]
        assert_waiting_for_sign_in(client, run_id)
    fpl.token, fpl.down = "good", True
    assert client.post(f"/api/runs/{run_id}/continue", json={}).status_code == 409
    assert_waiting_for_sign_in(client, run_id)
    assert fpl.snapshot_reads == 0


def test_a_run_waiting_for_sign_in_never_resumes_by_itself(tmp_path: Path) -> None:
    fpl = FakeFpl(token=None)
    run_id = start(fpl.client(tmp_path))["run_id"]
    fpl.token = "good"

    restarted = fpl.client(tmp_path)
    svc: WorkflowService = restarted.app.state.workflow  # type: ignore[attr-defined]
    svc.resume_unfinished()
    assert svc.continue_overdue_swipes(datetime(2027, 1, 1, tzinfo=UTC)) == []

    assert_waiting_for_sign_in(restarted, run_id)
    assert fpl.snapshot_reads == 0
    assert restarted.post("/api/runs").status_code == 409
