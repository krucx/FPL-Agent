"""Preparing the next stage ahead (#181): cheap deterministic work is done while the owner is
on a stage, used only for exactly the inputs it was made from, and never calls the LLM."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_sign_in import NOW, FakeFpl
from wf_support import (
    GOOD_EXPLANATION,
    NO_OPINION,
    league_snapshot,
    league_with_targets,
    reply,
    router_factory,
)

from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader
from fpl_agent.prior import PlayerPrior
from fpl_agent.shadow import DisabledOddsSource
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.api import WorkflowService, workflow_router
from fpl_agent.workflow.graph import PriorFetch
from fpl_agent.workflow.preferences import Preferences


class App:
    """The workflow API over fakes, with its spans. `background=False` prepares inline."""

    def __init__(self, tmp_path: Path, *, background: bool = False) -> None:
        self.fpl = FakeFpl()
        self.llm = router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)] * 3)
        self.spans = InMemorySpanExporter()
        provider = setup_tracing(enabled=True, exporter=self.spans)
        snap = league_snapshot(league_with_targets())
        reader = FplAccountReader(
            self.fpl,
            authority="https://issuer.test",
            base_url="https://fpl.test/api",
            http=httpx.Client(transport=httpx.MockTransport(self.fpl.respond)),
        )
        self.service = WorkflowService(
            tmp_path,
            fetch_snapshot=lambda: snap,
            account_reader=reader,
            router_factory=self.llm,
            odds_source=DisabledOddsSource(),
            tracer=provider.get_tracer("test"),
            background=background,
            now=lambda: NOW,
        )
        app = FastAPI()
        app.state.workflow = self.service
        app.include_router(workflow_router, prefix="/api")
        self.client = TestClient(app)

    def post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.client.post(f"/api{path}", json=body or {})
        response.raise_for_status()
        return dict(response.json())

    def run(self, run_id: str) -> dict[str, Any]:
        return dict(self.client.get(f"/api/runs/{run_id}").json())

    def start(self) -> str:
        return str(self.post("/runs")["run_id"])

    def to_swipes(self) -> str:
        run_id = self.start()
        self.post(f"/runs/{run_id}/strategy")
        assert self.run(run_id)["stage"] == "swipes"
        return run_id

    def continue_to_plan(self, run_id: str) -> dict[str, Any]:
        self.spans.clear()
        run = self.post(f"/runs/{run_id}/continue", {"acknowledged": True})
        assert run["status"] == "done", run["failure"]
        return run

    def reused(self, node: str) -> bool:
        [span] = [s for s in self.spans.get_finished_spans() if s.name == f"workflow.node.{node}"]
        return bool((span.attributes or {})["prepared.reused"])

    def ready(self) -> str | None:
        [progress] = self.client.get("/api/workflow/progress").json()
        return progress["ready_ahead"]


def test_continuing_from_swipes_uses_the_plan_numbers_prepared_while_the_owner_swiped(
    tmp_path: Path,
) -> None:
    app = App(tmp_path)
    run_id = app.to_swipes()

    assert app.ready() == "The Plan's numbers for your Swipes so far are ready."
    run = app.continue_to_plan(run_id)

    assert app.reused("optimise") and app.reused("chips")
    assert run["plan"]["starting_xi"] and run["chip_report"]


def test_a_changed_swipe_discards_the_prepared_plan_and_prepares_the_new_one(
    tmp_path: Path,
) -> None:
    app = App(tmp_path)
    run_id = app.to_swipes()
    cards = app.run(run_id)["shortlist"]
    target = next(card["player_id"] for card in cards if card["category"] == "transfer")

    app.client.put(
        f"/api/runs/{run_id}/swipes",
        json={"reactions": [{"player_id": target, "kind": "lock"}]},
    ).raise_for_status()
    plan = app.continue_to_plan(run_id)["plan"]

    # Prepared again for the new Swipe, not the Plan numbers from before it.
    assert app.reused("optimise")
    assert target in {*plan["starting_xi"], *plan["bench"]}


def test_work_prepared_from_inputs_that_changed_is_not_used(tmp_path: Path) -> None:
    app = App(tmp_path)
    run_id = app.to_swipes()
    # Changed behind the app's back: nothing asks for the work to be redone.
    app.service.store.set_setting("projection_minutes_from_starts", False)
    app.spans.clear()
    app.post(f"/runs/{run_id}/strategy", {"override": {"horizon": 2}})

    assert not app.reused("project")


def test_projections_and_the_shortlist_are_ready_when_the_strategy_is_confirmed(
    tmp_path: Path,
) -> None:
    app = App(tmp_path)
    run_id = app.start()

    assert app.ready() == "Projections and the Shortlist are ready for your saved Strategy."
    app.spans.clear()
    app.post(f"/runs/{run_id}/strategy")

    assert app.reused("project") and app.reused("shortlist")
    assert app.run(run_id)["shortlist"]


def test_no_llm_call_is_made_ahead_of_the_stage_that_needs_it(tmp_path: Path) -> None:
    app = App(tmp_path)
    app.service.save_preferences(Preferences(strategy="Play it safe."))

    run_id = app.start()
    assert app.llm.backend.prompts == []  # waiting at Strategy, with the Shortlist prepared

    app.post(f"/runs/{run_id}/strategy")
    assert len(app.llm.backend.prompts) == 1  # the Strategy only, no Plan explanation yet


def test_a_preparation_that_fails_leaves_the_run_to_do_the_work_itself(
    tmp_path: Path, monkeypatch
) -> None:
    app = App(tmp_path)

    def broken(_run_id: str) -> list[str]:
        raise RuntimeError("no preparation today")

    monkeypatch.setattr(app.service.workflow, "prepare", broken)
    run = app.continue_to_plan(app.to_swipes())

    assert run["plan"] and not app.reused("optimise")
    assert app.ready() is None


def test_preparation_runs_off_the_request_path(tmp_path: Path, monkeypatch) -> None:
    app = App(tmp_path, background=True)
    started, release = threading.Event(), threading.Event()

    def slow(_run_id: str) -> list[str]:
        started.set()
        release.wait(5)
        return []

    monkeypatch.setattr(app.service.workflow, "prepare", slow)
    run_id = app.start()
    assert started.wait(5)

    # The preparation is stuck, and the owner's screen still answers and moves on.
    assert app.ready() is None
    app.post(f"/runs/{run_id}/strategy")
    release.set()


def test_the_plan_screen_is_prepared_when_the_run_finishes(tmp_path: Path) -> None:
    fpl = FakeFpl()
    snap = league_snapshot()
    reader = FplAccountReader(
        fpl,
        authority="https://issuer.test",
        base_url="https://fpl.test/api",
        http=httpx.Client(transport=httpx.MockTransport(fpl.respond)),
    )
    client = TestClient(
        create_app(
            tmp_path,
            frontend_dist=None,
            account_reader=reader,
            fetch_snapshot=lambda: snap,
            router_factory=router_factory([reply(GOOD_EXPLANATION)]),
            now=lambda: NOW,
        ),
        base_url="http://localhost",
    )

    def wait_for(read: Callable[[], bool]) -> None:
        until = time.monotonic() + 10
        while not read():
            assert time.monotonic() < until, client.get("/api/runs/latest").json()
            time.sleep(0.05)

    def progress() -> dict[str, Any]:
        return dict(client.get("/api/workflow/progress").json()[0])

    def answer(path: str, body: dict[str, Any]) -> bool:
        # The wait shows before the background step lets go of the Run (409 until then).
        return client.post(f"/api/runs/{run_id}/{path}", json=body).status_code == 200

    run_id = client.post("/api/runs").json()["run_id"]
    wait_for(lambda: progress()["stage"] == "Strategy" and progress()["status"] == "waiting")
    wait_for(lambda: answer("strategy", {}))
    wait_for(lambda: progress()["stage"] == "Swipes" and progress()["status"] == "waiting")
    wait_for(lambda: answer("continue", {"acknowledged": True}))

    wait_for(lambda: progress()["ready_ahead"] == "The Plan screen is ready.")

    # Nobody opened the review; it was made from the Run's data without another FPL read.
    assert (tmp_path / "review-state.json").is_file()
    reads = len(fpl.requests)
    assert client.get("/api/review").json()["plan"]["xi"]
    assert len(fpl.requests) == reads


def test_a_new_data_stage_discards_everything_prepared_from_the_earlier_one(
    tmp_path: Path,
) -> None:
    app = App(tmp_path)
    prior = {"points_per_90": 2.0}
    app.service.workflow._fetch_priors = lambda snap, _squad, _progress: PriorFetch(
        {p["id"]: PlayerPrior(prior["points_per_90"], 1.0) for p in snap.bootstrap["elements"]}
    )

    def plan_points() -> float:
        run_id = app.to_swipes()
        return float(app.continue_to_plan(run_id)["plan"]["projected_points"])

    before = plan_points()
    # The same FPL responses (so the same Snapshot file name) with a different prior.
    prior["points_per_90"] = 9.0

    assert plan_points() > before
