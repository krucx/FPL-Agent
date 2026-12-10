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
    latest = results[-1]
    assert latest["columns"] == ["row", "player_id", "price"]
    rows = latest["rows"][skip : skip + 5]
    return {
        "cards": [
            {
                "player_id": pid,
                "reason": reason.format(price=price),
                "citations": [{"round": latest["round"], "row": row}],
            }
            for row, pid, price in rows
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
    lesson = Lesson(
        "ars-mid", 1, "Arsenal", [3], 0.1, 4, 50, 60, snap.gameweek + 3, note="Arsenal MID +10%"
    )
    expired = Lesson(
        "che-def", 2, "Chelsea", [2], -0.1, 4, 50, 40, snap.gameweek - 1, note="Chelsea DEF -10%"
    )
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


def test_a_rejection_names_every_problem_so_the_retry_can_fix_them_all(
    snap: Snapshot, data: PlayerDataset
) -> None:
    def bad(prompt: str) -> dict[str, Any]:
        answer = picks(prompt)
        answer["cards"][0]["reason"] = "Costs £99.7m."
        answer["cards"][2]["citations"] = [{"round": 1, "row": 4}]  # the next player's row
        return answer

    backend = Scripted([query(), bad, picks])

    result = curate(snap, data, backend)

    first, third, fourth = (result.queries[0]["rows"][i][0] for i in (0, 2, 3))
    retry = backend.prompts[2][0]
    assert f"Player {first}'s reason uses numbers missing from the cited rows: 99.7." in retry
    assert f"Player {third} must cite a row with his player_id; round 1 row 4 is {fourth}" in retry
    assert result.cards


def gameweek_cards(reason: str) -> Any:
    """Five cards whose reason quotes next week's (near) and the week after's (far) points."""

    def answer(prompt: str) -> dict[str, Any]:
        latest = json.loads(prompt.split("Query results: ")[1].splitlines()[0])[-1]
        return {
            "cards": [
                {
                    "player_id": pid,
                    "reason": reason.format(near=near, far=far, total=total),
                    "citations": [{"round": 1, "row": row}],
                }
                for row, pid, near, far, total in latest["rows"][:5]
            ]
        }

    return answer


# The Snapshot's next Gameweek is 14. No column here holds Gameweek 13, 16 or 99.
GAMEWEEK_SQL = (
    "SELECT player_id, proj_gw_1, proj_gw_2, proj_total FROM players "
    "WHERE in_pool = 1 AND proj_gw_1 <> proj_gw_2 ORDER BY player_id LIMIT 6"
)


@pytest.fixture(scope="module")
def uneven(data: PlayerDataset) -> PlayerDataset:
    """Distinct points per Gameweek, so a figure given to the wrong one is visible."""
    rows = tuple(
        {**r, "proj_gw_1": 7.16 + i / 100, "proj_gw_2": 5.63 + i / 100, "proj_total": 31.5}
        for i, r in enumerate(data.rows)
    )
    return PlayerDataset(data.gameweek, data.columns, rows)


@pytest.mark.parametrize(
    "reason",
    [
        "Projects {near} in GW14.",
        "Projects {near} points in Gameweek 14 and {far} in Gameweek 15.",
        "Projects {total} with good fixtures in GWs 14 and 15.",
        "Good fixtures in GW14-15.",
    ],
)
def test_a_reason_may_name_the_gameweek_of_a_cited_column(
    snap: Snapshot, uneven: PlayerDataset, reason: str
) -> None:
    assert snap.gameweek == 14
    backend = Scripted([query(GAMEWEEK_SQL), gameweek_cards(reason)])

    result = curate(snap, uneven, backend)

    assert result.cards and "14" in result.cards[0]["reason"]


@pytest.mark.parametrize(
    "reason",
    [
        "Projects {near} in GW99.",  # no such Gameweek
        "Projects {near} in GW16.",  # in the Horizon, but not in the cited columns
        "Projects {near} over GWs 14 to 16.",
        "Projects {far} in GW14.",  # Gameweek 15's points
        "Projects {near} projected points for Gameweek 15.",
        "Projects {total} points in GW14.",  # the Horizon's points
        "Projects 14 points.",  # a Gameweek number is not a points total
        "Good in GW14 and 15 points.",
        "Projects next Gameweek 14 points.",
        "Over the next GWs 14 to 15 points.",
        "Owned next GW 14% of the time.",
        "Costs £14m for GW14.",
        "Projects 9.99 in GW14.",
    ],
)
def test_a_wrong_gameweek_or_a_figure_from_another_is_still_rejected(
    snap: Snapshot, uneven: PlayerDataset, reason: str
) -> None:
    bad = gameweek_cards(reason)
    backend = Scripted([query(GAMEWEEK_SQL), bad, bad])

    result = curate(snap, uneven, backend)

    assert result.cards is None and result.notice


@pytest.mark.parametrize(
    ("reason", "accepted"),
    [
        ("Strong xG over the last 5 GWs.", True),
        ("Projects {total} over the next 4 Gameweeks.", True),
        ("Strong xG over the last 4 GWs.", False),  # the dataset's window is 5
        ("Projects {total} over the next 5 Gameweeks.", False),  # the Horizon is 4
        ("Scored 5 over the last 5 GWs.", False),  # only the window's length is allowed
    ],
)
def test_a_reason_may_give_the_length_of_the_datasets_own_windows(
    snap: Snapshot, uneven: PlayerDataset, reason: str, accepted: bool
) -> None:
    columns = tuple(c for c in uneven.columns if c.name != "proj_gw_5")
    four = PlayerDataset(
        uneven.gameweek, columns, tuple({c.name: r[c.name] for c in columns} for r in uneven.rows)
    )
    answer = gameweek_cards(reason)
    backend = Scripted(
        [
            query(GAMEWEEK_SQL.replace("proj_gw_1 <>", "player_id > 5 AND proj_gw_1 <>")),
            answer,
            answer,
        ]
    )

    result = curate(snap, four, backend)

    assert (result.cards is not None) is accepted


def test_repeated_ungrounded_picks_fall_back_but_keep_the_queries(
    snap: Snapshot, data: PlayerDataset
) -> None:
    ungrounded = lambda p: picks(p, reason="Costs £99.7m.")  # noqa: E731
    backend = Scripted([query(), ungrounded, ungrounded, ungrounded, ungrounded])

    result = curate(snap, data, backend)

    assert result.cards is None
    assert result.notice
    assert len(result.queries) == 1 and result.queries[0]["rows"]
    assert len(result.rejected) == 2  # why each reply failed, saved with the Run
    assert "missing from the cited rows: 99.7" in result.rejected[0][0]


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
