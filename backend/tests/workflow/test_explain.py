"""Explaining the Plan through the grounding validator, with a deterministic fallback."""

from __future__ import annotations

from wf_support import GOOD_EXPLANATION, league_snapshot, reply, router_factory

from fpl_agent.llm.backends import BackendError
from fpl_agent.plan import make_plan
from fpl_agent.workflow.explain import explain_plan
from plan_helpers import team

SNAP = league_snapshot()
PLAN = make_plan(SNAP, team())


def test_a_grounded_explanation_is_used() -> None:
    grounding_checks = []
    explanation, notice = explain_plan(
        PLAN,
        SNAP,
        router_factory([reply(GOOD_EXPLANATION)])(),
        on_grounding_check=lambda: grounding_checks.append(True),
    )

    assert explanation == {**GOOD_EXPLANATION, "source": "llm"}
    assert notice is None
    assert grounding_checks == [True]


def test_numbers_from_the_plan_facts_are_allowed() -> None:
    gain = f"{PLAN.projected_points:.1f}"
    text = {"summary": f"Keeping the squad projects {gain} points.", "risks": []}

    explanation, _ = explain_plan(PLAN, SNAP, router_factory([reply(text)])())

    assert explanation["source"] == "llm"


def test_rejected_twice_gives_the_plain_summary() -> None:
    made_up = {"summary": "Buy Haaland, he will score 17 points.", "risks": []}

    explanation, notice = explain_plan(
        PLAN, SNAP, router_factory([reply(made_up), reply(made_up)])()
    )

    assert explanation["source"] == "deterministic"
    assert f"Plan for Gameweek {PLAN.gameweek}" in explanation["summary"]
    assert notice is not None and "plain summary" in notice


def test_a_failing_backend_gives_the_plain_summary() -> None:
    explanation, notice = explain_plan(PLAN, SNAP, router_factory([BackendError("x")])())

    assert explanation["source"] == "deterministic"
    assert notice is not None


def test_deterministic_fallback_still_reports_the_grounding_stage() -> None:
    grounding_checks = []
    explain_plan(PLAN, SNAP, None, on_grounding_check=lambda: grounding_checks.append(True))
    assert grounding_checks == [True]
