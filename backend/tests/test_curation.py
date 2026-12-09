"""The LLM curation step over the Player dataset (spec D1, D2, D6, R2, R3, A7; ADR 0011)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from fpl_agent.llm.backends import BackendResult
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.plan import project
from fpl_agent.shortlist.curation import MAX_ROUNDS, NODE, curate_shortlist
from fpl_agent.shortlist.dataset import LESSON_MARK, PlayerDataset, build_player_dataset
from fpl_agent.snapshot import Snapshot
from fpl_agent.workflow.lessons import Lesson
from fpl_agent.workflow.preferences import ConvictionBet, Preferences
from plan_helpers import OWNED_IDS, team
from workflow.wf_support import league, league_snapshot

POOL_SQL = "SELECT player_id, price FROM players WHERE in_pool = 1 ORDER BY player_id LIMIT 6"


class Scripted:
    """A backend that answers each call from a list and records every prompt it sees."""

    name = "fake"

    def __init__(self, answers: list[Any]) -> None:
        self.answers = list(answers)
        self.prompts: list[tuple[str, str | None]] = []

    def complete(
        self, prompt: str, *, system: str | None, schema: Any, model: str | None
    ) -> BackendResult:
        self.prompts.append((prompt, system))
        answer = self.answers.pop(0)
        if callable(answer):
            answer = answer(prompt)
        return BackendResult(json.dumps(answer))


def router(backend: Scripted, *, call_cap: int = 12) -> Router:
    config = RouterConfig({NODE: NodeConfig((ProviderChoice("fake"),))}, call_cap=call_cap)
    return Router({"fake": backend}, config)


@pytest.fixture(scope="module")
def snap() -> Snapshot:
    boosted = [dict(p, points_per_game="9.0") if p["id"] not in OWNED_IDS else p for p in league()]
    return league_snapshot(boosted)


@pytest.fixture(scope="module")
def data(snap: Snapshot) -> PlayerDataset:
    return build_player_dataset(snap, team(), project(snap, 5))


def query(sql: str = POOL_SQL, *, last: bool = True) -> dict[str, Any]:
    return {"sql": sql, "last_query": last}


def picks(prompt: str, *, reason: str = "Costs £{price}m.", skip: int = 0) -> dict[str, Any]:
    """Pick five rows of the latest query, after `skip` rows, each citing its own row."""
    results = json.loads(prompt.split("Query results: ")[1].splitlines()[0])
    rows = results[-1]["rows"][skip : skip + 5]
    return {
        "cards": [
            {
                "player_id": pid,
                "reason": reason.format(price=price),
                "citations": [{"round": len(results), "row": i}],
            }
            for i, (pid, price) in enumerate(rows, skip + 1)
        ]
    }


def curate(
    snap: Snapshot,
    data: PlayerDataset,
    backend: Scripted,
    *,
    prefs: Preferences | None = None,
    lessons: list[Lesson] | None = None,
    call_cap: int = 12,
) -> Any:
    return curate_shortlist(
        snap,
        data,
        router(backend, call_cap=call_cap),
        preferences=prefs or Preferences(),
        lessons=lessons or [],
        bans=[],
    )


def test_curation_sees_columns_strategy_bets_and_lessons_already_in_the_numbers(
    snap: Snapshot, data: PlayerDataset
) -> None:
    backend = Scripted([query(), picks])
    lesson = Lesson("ars-mid", 1, 3, 1.1, 3, snap.gameweek + 3, note="Arsenal MID +10%")
    expired = Lesson("che-def", 2, 2, 0.9, 3, snap.gameweek - 1, note="Chelsea DEF -10%")
    prefs = Preferences(
        strategy="Favour differentials under 5% ownership",
        conviction_bets=(ConvictionBet(player_id=12, kind="ban"),),
    )

    result = curate(snap, data, backend, prefs=prefs, lessons=[lesson, expired])

    prompt, system = backend.prompts[0]
    assert data.describe() in prompt  # columns and meanings, never the rows
    assert "Favour differentials under 5% ownership" in prompt
    assert '"player_id": 12' in prompt and '"kind": "ban"' in prompt
    assert f"Arsenal MID +10% {LESSON_MARK}" in prompt
    assert "Chelsea DEF" not in prompt
    assert system and "no tools" in system and "already in the numbers" in system
    assert result.notice is None


def test_queries_stop_at_three_rounds_and_each_sees_at_most_thirty_rows(
    snap: Snapshot, data: PlayerDataset
) -> None:
    wide = "SELECT player_id, price FROM players WHERE in_pool = 1 ORDER BY player_id"
    backend = Scripted([query(wide, last=False)] * MAX_ROUNDS + [picks])

    result = curate(snap, data, backend)

    assert MAX_ROUNDS == 3
    assert len(backend.prompts) == 4  # three query rounds, then the card selection
    assert [len(q["rows"]) for q in result.queries] == [30, 30, 30]
    assert all(q["truncated"] for q in result.queries)
    assert result.cards and len(result.cards) == 5


def test_the_llm_can_stop_after_one_round_and_its_cards_cite_the_rows(
    snap: Snapshot, data: PlayerDataset
) -> None:
    backend = Scripted([query(), picks])

    result = curate(snap, data, backend)

    assert len(result.queries) == 1
    rows = result.queries[0]["rows"]
    assert [c["player_id"] for c in result.cards] == [r[0] for r in rows[:5]]
    first = result.cards[0]
    assert first["picked_by"] == "llm" and "label" not in first
    assert first["reason"] == f"Costs £{rows[0][1]}m."
    assert first["citations"] == [{"round": 1, "row": 1}]


def test_a_player_outside_the_candidate_pool_is_retried(
    snap: Snapshot, data: PlayerDataset
) -> None:
    owned_starter = next(r["player_id"] for r in data.rows if r["owned"] and r["in_starting_xi"])
    sql = (
        f"SELECT player_id, price FROM players WHERE in_pool = 1 OR player_id = {owned_starter} "
        f"ORDER BY (player_id = {owned_starter}) DESC, player_id LIMIT 6"
    )
    backend = Scripted([query(sql), picks, lambda p: picks(p, skip=1)])

    result = curate(snap, data, backend)

    assert "Candidate pool" in backend.prompts[2][0]  # the rejection is fed back
    assert owned_starter not in [c["player_id"] for c in result.cards]


def test_a_reason_with_a_number_missing_from_the_cited_rows_is_retried(
    snap: Snapshot, data: PlayerDataset
) -> None:
    backend = Scripted([query(), lambda p: picks(p, reason="Costs £99.7m."), picks])

    result = curate(snap, data, backend)

    assert "numbers missing from the cited rows" in backend.prompts[2][0]
    assert result.cards and "99.7" not in result.cards[0]["reason"]


def test_a_citation_to_a_row_that_was_not_returned_is_retried(
    snap: Snapshot, data: PlayerDataset
) -> None:
    def bad(prompt: str) -> dict[str, Any]:
        answer = picks(prompt)
        answer["cards"][0]["citations"] = [{"round": 1, "row": 31}]
        return answer

    backend = Scripted([query(), bad, picks])

    result = curate(snap, data, backend)

    assert "row that was not returned" in backend.prompts[2][0]
    assert result.cards


def test_repeated_ungrounded_picks_fall_back_but_keep_the_queries(
    snap: Snapshot, data: PlayerDataset
) -> None:
    ungrounded = lambda p: picks(p, reason="Costs £99.7m.")  # noqa: E731
    backend = Scripted([query(), ungrounded, ungrounded, ungrounded, ungrounded])

    result = curate(snap, data, backend)

    assert result.cards is None
    assert result.notice
    assert len(result.queries) == 1 and result.queries[0]["rows"]


def test_a_refused_query_is_kept_and_falls_back(snap: Snapshot, data: PlayerDataset) -> None:
    backend = Scripted([query("DELETE FROM players")])

    result = curate(snap, data, backend)

    assert result.cards is None
    assert result.queries[0]["sql"] == "DELETE FROM players"
    assert "refused" in result.queries[0]["error"]
    assert result.notice == "The query runner refused a Shortlist query."


def test_hitting_the_call_cap_falls_back(snap: Snapshot, data: PlayerDataset) -> None:
    backend = Scripted([query(last=False), query(last=False)])

    result = curate(snap, data, backend, call_cap=2)

    assert result.cards is None and result.notice
    assert len(result.queries) == 2


def test_no_router_falls_back_with_a_notice(snap: Snapshot, data: PlayerDataset) -> None:
    result = curate_shortlist(snap, data, None, preferences=Preferences(), lessons=[], bans=[])

    assert result.cards is None and result.notice
