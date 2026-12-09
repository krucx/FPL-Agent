"""The Gameweek workflow's Data, Strategy, Swipes and Plan stages through the HTTP API."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from wf_support import (
    GOOD_EXPLANATION,
    NO_OPINION,
    league_snapshot,
    league_with_targets,
    reply,
    router_factory,
)

from fpl_agent.llm.backends import BackendError, NotLoggedInError
from fpl_agent.workflow.api import WorkflowService, workflow_router
from fpl_agent.workflow.service import team_file
from plan_helpers import team

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def stage_client(tmp_path: Path, script: list[object] | None = None, **kw: Any) -> TestClient:
    snap = kw.pop("snap", None) or league_snapshot()
    opts: dict[str, Any] = {
        "fetch_snapshot": lambda: snap,
        "fetch_team": lambda _s: team(),
        "router_factory": router_factory(
            script if script is not None else [reply(NO_OPINION), reply(GOOD_EXPLANATION)]
        ),
        "background": False,
        "now": lambda: NOW,
        "retry_delay_s": 0,
    }
    opts.update(kw)
    svc = WorkflowService(tmp_path, **opts)
    app = FastAPI()
    app.state.workflow = svc
    app.include_router(workflow_router, prefix="/api")
    return TestClient(app)


def start(client: TestClient) -> dict[str, Any]:
    run_id = client.post("/api/runs").json()["run_id"]
    return dict(client.get(f"/api/runs/{run_id}").json())


def test_a_started_run_fetches_data_then_waits_at_strategy(tmp_path: Path) -> None:
    run = start(stage_client(tmp_path))

    assert run["status"] == "paused"
    assert run["stage"] == "strategy"
    assert run["stages"] == {
        "data": "done",
        "strategy": "waiting",
        "swipes": "pending",
        "plan": "pending",
    }
    assert run["shortlist"] == [] and run["plan"] is None
    sources = {s["id"]: s for s in run["sources"]}
    assert sources["fpl"]["required"] and sources["fpl"]["status"] == "ok"
    assert sources["fpl"]["fetched_at"]
    assert sources["team"]["required"] and sources["team"]["status"] == "ok"
    assert not sources["odds"]["required"]


def test_continuing_strategy_unchanged_uses_the_saved_default_and_waits_at_swipes(
    tmp_path: Path,
) -> None:
    client = stage_client(tmp_path, snap=league_snapshot(league_with_targets()))
    client.put("/api/preferences", json={"strategy": "play it safe", "horizon": 4})
    run = start(client)

    run = client.post(f"/api/runs/{run['run_id']}/strategy", json={}).json()

    assert run["status"] == "paused" and run["stage"] == "swipes"
    assert run["stages"]["strategy"] == "done" and run["stages"]["swipes"] == "waiting"
    assert run["strategy_override"] is None
    assert run["rules"]["horizon"] == 4
    owned = {p.player_id for p in team().players}
    targets = [c["player_id"] for c in run["shortlist"] if c.get("category") != "bench"]
    assert targets and not owned & set(targets)


def test_a_gameweek_only_strategy_override_leaves_the_saved_default_alone(
    tmp_path: Path,
) -> None:
    factory = router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)])
    client = stage_client(tmp_path, router_factory=factory)
    client.put("/api/preferences", json={"strategy": "play it safe", "horizon": 4})
    run = start(client)
    override = {"strategy": "chase the double gameweek", "presets": ["safe"], "horizon": 2}

    run = client.post(f"/api/runs/{run['run_id']}/strategy", json={"override": override}).json()

    assert run["strategy_override"] == override
    assert run["rules"]["horizon"] == 2
    assert "chase the double gameweek" in factory.backend.prompts[0]
    saved = client.get("/api/preferences").json()["preferences"]
    assert saved["strategy"] == "play it safe" and saved["horizon"] == 4


def test_an_invalid_strategy_override_is_refused(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run = start(client)

    response = client.post(
        f"/api/runs/{run['run_id']}/strategy", json={"override": {"presets": ["yolo"]}}
    )

    assert response.status_code == 422
    assert client.get(f"/api/runs/{run['run_id']}").json()["stage"] == "strategy"


def at_swipes(client: TestClient) -> dict[str, Any]:
    run = start(client)
    return dict(client.post(f"/api/runs/{run['run_id']}/strategy", json={}).json())


def test_missing_llm_sign_in_pauses_strategy_and_resumes_the_same_run(tmp_path: Path) -> None:
    factory = router_factory(
        [
            NotLoggedInError("sign-in required"),
            NotLoggedInError("sign-in required"),
            reply(NO_OPINION),
        ]
    )
    client = stage_client(tmp_path, router_factory=factory)
    run_id = start(client)["run_id"]
    strategy = {"override": {"strategy": "protect my bench", "horizon": 2, "presets": []}}
    path = f"/api/runs/{run_id}/strategy"
    [review_notice] = client.get("/api/workflow/notifications").json()

    run = client.post(path, json=strategy).json()
    assert (run["status"], run["stage"], run["stages"]["strategy"]) == (
        "paused",
        "strategy",
        "waiting",
    )
    assert run["plan"] is None and run["shortlist"] == []
    [progress] = client.get("/api/workflow/progress").json()
    [notice] = client.get("/api/workflow/notifications").json()
    assert progress["status"] == "waiting"
    assert "`make llm-login`" in progress["pause"]["steps"][0]
    assert notice["pause"] == progress["pause"]
    assert notice["id"] != review_notice["id"]

    restarted = stage_client(tmp_path, router_factory=factory)
    restarted.app.state.workflow.resume_unfinished()  # type: ignore[attr-defined]
    assert len(factory.backend.prompts) == 1
    still_paused = restarted.post(path, json=strategy).json()
    assert still_paused["stage"] == "strategy", (
        still_paused["status"],
        still_paused["notices"],
        still_paused["failure"],
        len(factory.backend.prompts),
    )

    resumed = restarted.post(path, json=strategy).json()
    assert (resumed["run_id"], resumed["status"], resumed["stage"]) == (run_id, "paused", "swipes")
    assert resumed["strategy_override"] == strategy["override"]
    assert resumed["rules"]["horizon"] == 2
    assert all("protect my bench" in prompt for prompt in factory.backend.prompts)


def test_missing_llm_sign_in_uses_a_plain_summary_for_an_available_plan(tmp_path: Path) -> None:
    client = stage_client(tmp_path, [NotLoggedInError("sign-in required")])
    run = at_swipes(client)

    done = client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True}).json()

    assert done["status"] == "done" and done["plan"]
    assert done["explanation"]["source"] == "deterministic"


def test_skipping_unreviewed_swipes_needs_acknowledgement(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run = at_swipes(client)

    refused = client.post(f"/api/runs/{run['run_id']}/continue", json={})
    assert refused.status_code == 409
    assert client.get(f"/api/runs/{run['run_id']}").json()["plan"] is None

    done = client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True}).json()

    assert done["status"] == "done" and done["stage"] == "plan"
    assert done["stages"] == {
        "data": "done",
        "strategy": "done",
        "swipes": "bypassed",
        "plan": "done",
    }
    assert done["plan"] and done["explanation"]


def test_a_completed_run_has_one_plan_notification_after_restart(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = at_swipes(client)["run_id"]
    kinds = [n["kind"] for n in client.get("/api/workflow/notifications").json()]
    assert kinds == ["run_paused"]

    client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).raise_for_status()
    notifications = client.get("/api/workflow/notifications").json()
    assert [(n["kind"], n["gameweek"], n["run_id"]) for n in notifications] == [
        ("run_succeeded", 14, run_id)
    ]

    restarted = stage_client(tmp_path)
    restarted.app.state.workflow.resume_unfinished()  # type: ignore[attr-defined]
    assert restarted.get("/api/workflow/notifications").json() == notifications


def test_repeating_a_failed_run_keeps_one_failure_notification_for_its_gameweek(
    tmp_path: Path,
) -> None:
    def no_team(_snap: Any) -> Any:
        raise ConnectionError("FPL is down")

    client = stage_client(tmp_path, fetch_team=no_team)
    run_id = start(client)["run_id"]
    notifications = client.get("/api/workflow/notifications").json()
    assert [(n["kind"], n["gameweek"], n["run_id"]) for n in notifications] == [
        ("run_failed", 14, run_id)
    ]

    client.post(f"/api/runs/{run_id}/retry").raise_for_status()
    assert client.get("/api/workflow/notifications").json() == notifications


def test_continuing_after_every_card_is_swiped_needs_no_acknowledgement(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run = at_swipes(client)
    reactions = [{"player_id": c["player_id"], "kind": "skip"} for c in run["shortlist"]]

    done = client.post(f"/api/runs/{run['run_id']}/swipes", json={"reactions": reactions})

    assert done.status_code == 200
    assert done.json()["stages"]["swipes"] == "done"


def test_bypassing_strategy_review_is_recorded(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run = start(client)

    run = client.post(f"/api/runs/{run['run_id']}/strategy", json={"bypass": True}).json()

    assert run["stages"]["strategy"] == "bypassed" and run["stage"] == "swipes"


def test_revisiting_strategy_makes_swipes_and_plan_stale_until_recomputed(
    tmp_path: Path,
) -> None:
    script = [reply(NO_OPINION), reply(GOOD_EXPLANATION), reply(NO_OPINION)]
    script.append(reply(GOOD_EXPLANATION))
    client = stage_client(tmp_path, script, background=True)
    run = at_swipes_when_idle(client)
    first = client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True})
    assert first.json()["stages"]["plan"] == "done"

    changed = client.post(
        f"/api/runs/{run['run_id']}/strategy", json={"override": {"horizon": 2}}
    ).json()
    assert changed["status"] == "running"

    run = wait_idle(client, run["run_id"])
    assert run["stage"] == "swipes"
    assert run["stages"]["swipes"] == "waiting" and run["stages"]["plan"] == "stale"
    assert run["plan"] == first.json()["plan"]  # the old Plan stays visible, marked stale
    assert run["rules"]["horizon"] == 2

    redone = client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True})
    assert redone.json()["stages"]["plan"] == "done"


def wait_idle(client: TestClient, run_id: str) -> dict[str, Any]:
    import time

    for _ in range(200):
        run = dict(client.get(f"/api/runs/{run_id}").json())
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("the Run did not pause")


def at_swipes_when_idle(client: TestClient) -> dict[str, Any]:
    run_id = client.post("/api/runs").json()["run_id"]
    wait_idle(client, run_id)
    client.post(f"/api/runs/{run_id}/strategy", json={})
    return wait_idle(client, run_id)


def test_an_unavailable_team_is_retried_then_blocks_the_plan(tmp_path: Path) -> None:
    calls = []

    def no_team(_snap: Any) -> Any:
        calls.append(1)
        raise ConnectionError("FPL is down")

    client = stage_client(tmp_path, fetch_team=no_team)
    run = start(client)

    assert len(calls) == 3
    assert run["status"] == "failed" and run["plan"] is None
    assert run["stage"] == "data" and run["stages"]["data"] == "failed"
    team_source = next(s for s in run["sources"] if s["id"] == "team")
    assert team_source["status"] == "failed" and "after 3 tries" in team_source["detail"]
    assert client.post(f"/api/runs/{run['run_id']}/strategy", json={}).status_code == 409


def test_a_team_that_answers_on_retry_continues(tmp_path: Path) -> None:
    calls = []

    def flaky(_snap: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("blip")
        return team()

    run = start(stage_client(tmp_path, fetch_team=flaky))

    assert run["stage"] == "strategy" and run["stages"]["data"] == "done"


def test_an_unavailable_optional_source_warns_and_planning_continues(tmp_path: Path) -> None:
    class BrokenOdds:
        def fetch(self, _fixtures: Any) -> Any:
            raise TimeoutError

    client = stage_client(tmp_path, odds_source=BrokenOdds())
    run = at_swipes(client)
    done = client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True}).json()

    odds = next(s for s in done["sources"] if s["id"] == "odds")
    assert odds["status"] == "warning" and not odds["required"]
    assert any(n.startswith("Betting odds unavailable") for n in done["notices"])
    assert done["status"] == "done" and done["plan"]


def test_retrying_data_after_the_team_returns_reaches_strategy(tmp_path: Path) -> None:
    down = [True]

    def fetch_team(_snap: Any) -> Any:
        if down[0]:
            raise ConnectionError("FPL is down")
        return team()

    client = stage_client(tmp_path, fetch_team=fetch_team)
    run = start(client)
    down[0] = False

    assert client.post(f"/api/runs/{run['run_id']}/retry").status_code == 202
    run = client.get(f"/api/runs/{run['run_id']}").json()

    assert run["stage"] == "strategy" and run["stages"]["data"] == "done"
    assert {s["id"]: s["status"] for s in run["sources"]}["team"] == "ok"


def test_changing_strategy_after_approval_withdraws_the_approval(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    run = at_swipes(client)
    client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True})
    svc.save_apply_checkpoint(run["run_id"], {"plan_id": "approved-plan", "phase": "approved"})
    assert client.get(f"/api/runs/{run['run_id']}").json()["approved"] is True

    response = client.post(f"/api/runs/{run['run_id']}/strategy", json={})

    assert response.status_code == 200
    assert svc.get_apply_checkpoint(run["run_id"]) is None
    assert client.get(f"/api/runs/{run['run_id']}").json()["approved"] is False


def test_strategy_cannot_change_while_an_apply_is_unverified(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    run = at_swipes(client)
    client.post(f"/api/runs/{run['run_id']}/continue", json={"acknowledged": True})
    svc.save_apply_checkpoint(run["run_id"], {"plan_id": "approved-plan", "phase": "before_write"})

    response = client.post(f"/api/runs/{run['run_id']}/strategy", json={})

    assert response.status_code == 409 and "read the FPL team back" in response.text


def test_the_review_shows_the_plan_recomputed_after_a_strategy_change(tmp_path: Path) -> None:
    import json

    from fpl_agent.api import create_app

    snap = league_snapshot()
    owned = team()
    (tmp_path / "team.json").write_text(
        json.dumps(
            {
                "bank": owned.bank,
                "free_transfers": owned.free_transfers,
                "players": [
                    {"id": p.player_id, "selling_price": p.selling_price} for p in owned.players
                ],
            }
        )
    )
    script = [reply(NO_OPINION), reply(GOOD_EXPLANATION), reply(NO_OPINION)]
    script.append(reply(GOOD_EXPLANATION))
    client = TestClient(
        create_app(
            tmp_path,
            frontend_dist=None,
            fetch_snapshot=lambda: snap,
            run_team=team_file(tmp_path / "team.json"),
            router_factory=router_factory(script),
            now=lambda: NOW,
        ),
        base_url="http://localhost",
    )
    client.put("/api/preferences", json={"horizon": 5})
    run_id = at_swipes_when_idle(client)["run_id"]
    client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True})
    before = client.get("/api/review").json()["plan"]

    client.post(f"/api/runs/{run_id}/strategy", json={"override": {"horizon": 1}})
    wait_idle(client, run_id)
    assert client.get("/api/review").json()["plan"]["id"]  # read while the Plan is stale
    client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True})
    after = client.get("/api/review").json()["plan"]

    assert client.get(f"/api/runs/{run_id}").json()["rules"]["horizon"] == 1
    assert after["projected_points"] != before["projected_points"]
    assert len(after["warnings"]) == len(set(after["warnings"]))


def test_the_swipe_cutoff_never_bypasses_an_unreviewed_strategy(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    run = start(client)

    assert svc.continue_overdue_swipes(datetime(2026, 12, 5, 10, 59, tzinfo=UTC)) == []
    assert client.get(f"/api/runs/{run['run_id']}").json()["stages"]["strategy"] == "waiting"


def saved_before_review_stages(client: TestClient) -> str:
    """A Swipe wait checkpointed before Strategy and Swipes were recorded as review stages."""
    run_id = str(at_swipes(client)["run_id"])
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    svc.workflow.graph.update_state(
        {"configurable": {"thread_id": run_id}},
        {"strategy_review": None, "swipes_review": None, "sources": []},
    )
    return run_id


def test_a_run_paused_by_older_code_restores_as_a_swipe_wait(tmp_path: Path) -> None:
    run_id = saved_before_review_stages(stage_client(tmp_path))

    client = stage_client(tmp_path)
    client.app.state.workflow.resume_unfinished()  # type: ignore[attr-defined]

    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "paused" and run["stage"] == "swipes"
    assert run["stages"] == {
        "data": "done",
        "strategy": "done",
        "swipes": "waiting",
        "plan": "pending",
    }
    [progress] = client.get("/api/workflow/progress").json()
    assert (progress["stage"], progress["status"]) == ("Swipes", "waiting")
    assert progress["detail"] == "Nothing is running. It is waiting for your Swipes."
    assert progress["percent"] is None and progress["estimate"] is None
    assert progress["pause"]["steps"][0] == (
        "Review the Shortlist cards, then press Continue to Plan."
    )
    assert progress["pause"]["action"] == {"label": "Go to Swipes", "stage": "swipes"}
    [notice] = client.get("/api/workflow/notifications").json()
    assert (notice["kind"], notice["stage"], notice["run_id"]) == ("run_paused", "Swipes", run_id)
    assert notice["pause"] == progress["pause"] and notice["detail"] == progress["detail"]


def test_a_run_paused_by_older_code_continues_to_a_plan_with_every_stage_passed(
    tmp_path: Path,
) -> None:
    client = stage_client(tmp_path)
    run_id = saved_before_review_stages(client)

    done = client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).json()

    assert done["status"] == "done" and done["stage"] == "plan"
    assert done["stages"]["strategy"] == "done" and done["stages"]["plan"] == "done"
    [progress] = client.get("/api/workflow/progress").json()
    assert (progress["stage"], progress["status"]) == ("Plan", "succeeded")


def test_a_run_paused_by_older_code_lets_the_owner_change_strategy(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = saved_before_review_stages(client)

    response = client.post(
        f"/api/runs/{run_id}/strategy", json={"override": {"strategy": "", "horizon": 2}}
    )

    assert response.status_code == 200, response.text
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "paused" and run["stage"] == "swipes"
    assert run["rules"]["horizon"] == 2


def test_a_restart_after_the_owner_answered_a_wait_continues_the_run(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = start(client)["run_id"]
    # The app stops after saving the answer and before the Run moves on.
    client.app.state.workflow.workflow.choose_strategy(run_id, None)  # type: ignore[attr-defined]

    restarted = stage_client(tmp_path)
    restarted.app.state.workflow.resume_unfinished()  # type: ignore[attr-defined]

    run = restarted.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "paused" and run["stage"] == "swipes"
    assert run["stages"]["swipes"] == "waiting"


def test_a_strategy_wait_says_how_to_unblock_it_until_it_is_answered(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = start(client)["run_id"]

    [progress] = client.get("/api/workflow/progress").json()
    assert progress["pause"]["steps"] == [
        "Check this Gameweek's Strategy, then press Continue with this Strategy."
    ]
    assert progress["pause"]["action"]["stage"] == "strategy"
    [notice] = client.get("/api/workflow/notifications").json()
    assert notice["pause"] == progress["pause"]

    client.post(f"/api/runs/{run_id}/strategy", json={})
    client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True})

    [progress] = client.get("/api/workflow/progress").json()
    assert progress["pause"] is None
    kinds = [n["kind"] for n in client.get("/api/workflow/notifications").json()]
    assert kinds == ["run_succeeded"]


def test_a_paused_run_with_no_recorded_cause_lists_the_checks_in_order(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = start(client)["run_id"]
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    svc.workflow.graph.update_state(
        {"configurable": {"thread_id": run_id}},
        {"waiting_for_strategy": False, "strategy_review": ""},
    )

    [progress] = client.get("/api/workflow/progress").json()

    assert progress["status"] == "waiting"
    assert progress["detail"] == "Nothing is running. The cause is not recorded."
    assert [step.split()[0] for step in progress["pause"]["steps"]] == ["Restart", "If", "Then"]
    assert "`make up`" in progress["pause"]["steps"][0]
    assert "`make fpl-login`" in progress["pause"]["steps"][1]
    assert progress["pause"]["action"]["stage"] == "data"


def test_with_no_llm_provider_a_run_still_gets_through_strategy_to_swipes(tmp_path: Path) -> None:
    unavailable = [BackendError("no provider")] * 12
    client = stage_client(tmp_path, unavailable)
    client.put("/api/preferences", json={"strategy": "play it safe"})
    run = start(client)

    run = client.post(f"/api/runs/{run['run_id']}/strategy", json={}).json()

    assert (run["status"], run["stage"]) == ("paused", "swipes")
    assert run["stages"]["strategy"] == "done" and run["shortlist"]
    assert any("request failed" in notice for notice in run["notices"])


def test_a_run_cut_off_during_strategy_work_resumes_when_the_app_starts(tmp_path: Path) -> None:
    class Stopped(BaseException):
        pass

    def stop() -> Any:
        raise Stopped

    client = stage_client(tmp_path, router_factory=stop)
    client.put("/api/preferences", json={"strategy": "play it safe"})
    run_id = start(client)["run_id"]
    with pytest.raises(Stopped):
        client.post(f"/api/runs/{run_id}/strategy", json={})

    restarted = stage_client(tmp_path)
    restarted.app.state.workflow.resume_unfinished()  # type: ignore[attr-defined]

    run = restarted.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["stage"]) == ("paused", "swipes")
    assert run["shortlist"]


def test_a_run_that_cannot_continue_fails_instead_of_staying_running(tmp_path: Path) -> None:
    client = stage_client(tmp_path)
    run_id = start(client)["run_id"]
    for snapshot_file in (tmp_path / "snapshots").rglob("*"):
        if snapshot_file.is_file():
            snapshot_file.unlink()

    restarted = stage_client(tmp_path)
    restarted.post(f"/api/runs/{run_id}/strategy", json={})

    run = restarted.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "failed", run
    assert "could not continue" in run["failure"]["message"]


def test_the_latest_run_shows_the_plan_as_current_while_it_is_being_generated(
    tmp_path: Path,
) -> None:
    seen: list[dict[str, Any]] = []

    def explain_after_reading_the_latest_run() -> object:
        seen.append(client.get("/api/runs/latest").json())
        return reply(GOOD_EXPLANATION)

    client = stage_client(tmp_path, [reply(NO_OPINION), explain_after_reading_the_latest_run])
    run = at_swipes(client)
    reactions = [{"player_id": c["player_id"], "kind": "skip"} for c in run["shortlist"]]

    client.post(f"/api/runs/{run['run_id']}/swipes", json={"reactions": reactions})

    [during] = seen
    assert (during["status"], during["stage"]) == ("running", "plan")
    assert during["stages"]["swipes"] == "done" and during["stages"]["plan"] == "running"
