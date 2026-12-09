"""A Run's LLM answers are stored with it: counted through the production CLI adapters."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from test_llm_approval import (  # noqa: F401 - approval_run is a fixture
    NoFplCredentials,
    _recompute_plan,
    _wait_for_stage,
    approval_run,
)
from wf_support import NO_OPINION, league_snapshot, word_name

from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader
from fpl_agent.llm.prompts import DEFAULT_PROMPT_VERSIONS
from plan_helpers import team


@pytest.fixture
def planned(approval_run, tmp_path):  # noqa: F811
    """A finished Plan, and a function returning the CLI calls made since it was last asked."""
    client, run_id, mode = approval_run
    log = tmp_path / "cli-calls"

    def calls() -> list[str]:
        made = log.read_text().split() if log.exists() else []
        log.unlink(missing_ok=True)
        return made

    _, plan, _ = _recompute_plan(client, run_id)
    assert calls() == ["interpret", "research", "query", "curate", "explain"]
    return client, run_id, mode, calls, plan


def _change_strategy(client: TestClient, run_id: str, text: str):
    override = {"strategy": text, "presets": [], "horizon": 5}
    assert client.post(f"/api/runs/{run_id}/strategy", json={"override": override}).is_success
    _wait_for_stage(client, run_id, "swipes")
    assert client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).is_success
    return _wait_for_stage(client, run_id, "plan")


def test_revisiting_and_reloading_never_call_the_llm(planned):
    client, run_id, _, calls, first = planned

    for path in (f"/api/runs/{run_id}", "/api/runs/latest", "/api/runs", "/api/review"):
        assert client.get(path).is_success
    swipes, plan, warnings = _recompute_plan(client, run_id)

    assert calls() == []
    assert plan["explanation"] == first["explanation"]
    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."
    assert plan["llm_calls"] == first["llm_calls"]
    assert warnings == []


def test_a_restarted_app_reuses_the_runs_answers(planned, tmp_path):
    _, run_id, _, calls, first = planned
    snap = league_snapshot()
    restarted = TestClient(
        create_app(
            tmp_path,
            account_reader=FplAccountReader(NoFplCredentials()),
            run_team=lambda _: team(),
            fetch_snapshot=lambda: snap,
            now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
        )
    )

    _, plan, _ = _recompute_plan(restarted, run_id)

    assert calls() == []
    assert plan["explanation"] == first["explanation"]


def test_a_strategy_change_asks_again_only_for_the_pieces_whose_inputs_changed(
    planned, monkeypatch
):
    client, run_id, _, calls, first = planned

    # New words, same rules: the Plan the model saw is unchanged, but the words also steer
    # Shortlist curation (spec A7), so curation is asked again.
    _change_strategy(client, run_id, "stay cautious")
    assert calls() == ["interpret", "query", "curate"]

    # Words that change the rules, so the Plan changes too.
    sold = first["plan"]["starting_xi"][-1]
    banned = {**NO_OPINION, "bans": [{"player_id": sold, "name": word_name(sold)}]}
    monkeypatch.setenv("FPL_TEST_INTERPRETATION", json.dumps(banned))
    plan = _change_strategy(client, run_id, "sell him")
    assert sold not in plan["plan"]["starting_xi"] + plan["plan"]["bench"]
    assert calls() == ["interpret", "query", "curate", "explain"]

    # Going back to a Strategy already answered asks nothing.
    plan = _change_strategy(client, run_id, "play it safe")
    assert calls() == []
    assert plan["explanation"] == first["explanation"]


def test_a_new_prompt_version_asks_again_for_that_piece_only(planned, monkeypatch):
    client, run_id, _, calls, _ = planned
    monkeypatch.setitem(DEFAULT_PROMPT_VERSIONS, "explain", "v2")

    _recompute_plan(client, run_id)

    assert calls() == ["explain"]


def test_a_failed_piece_is_not_stored_and_is_asked_again(approval_run, tmp_path):  # noqa: F811
    client, run_id, mode = approval_run
    log = tmp_path / "cli-calls"
    mode.write_text("shortlist_failed")
    _recompute_plan(client, run_id)
    log.unlink()
    mode.write_text("")

    swipes, _, _ = _recompute_plan(client, run_id)

    assert log.read_text().split() == ["query", "curate"]
    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."


def test_swipes_on_a_finished_plan_bring_back_the_stored_explanation(planned):
    client, run_id, _, calls, first = planned
    sold = first["plan"]["starting_xi"][-1]

    changed = client.put(
        f"/api/runs/{run_id}/swipes", json={"reactions": [{"player_id": sold, "kind": "lock"}]}
    )
    assert changed.is_success, changed.text
    restored = client.put(f"/api/runs/{run_id}/swipes", json={"reactions": []}).json()

    assert calls() == []
    assert restored["explanation"] == first["explanation"]
