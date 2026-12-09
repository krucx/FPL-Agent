"""The read-only query runner over the Player dataset (spec R2)."""

from __future__ import annotations

import pytest

from fpl_agent.plan import project
from fpl_agent.shortlist.dataset import PlayerDataset, build_player_dataset
from fpl_agent.shortlist.query import QueryRejected, run_query
from plan_helpers import team
from workflow.wf_support import league_snapshot


@pytest.fixture(scope="module")
def data() -> PlayerDataset:
    snap = league_snapshot()
    return build_player_dataset(snap, team(), project(snap, 5))


def test_a_select_returns_named_columns_and_rows(data: PlayerDataset) -> None:
    result = run_query(
        data,
        "SELECT player_id, name, price FROM players "
        "WHERE position = 'DEF' AND price < 5.5 AND owned = 0 ORDER BY player_id LIMIT 3",
    )

    assert result.columns == ("player_id", "name", "price")
    assert [row[0] for row in result.rows] == [12, 13, 22]
    assert result.truncated is False


def test_booleans_are_stored_as_integers_so_queries_can_filter_on_them(
    data: PlayerDataset,
) -> None:
    owned = run_query(data, "SELECT count(*) FROM players WHERE owned = 1")

    assert owned.rows == ((15,),)


def test_a_cte_is_a_select(data: PlayerDataset) -> None:
    result = run_query(
        data, "WITH d AS (SELECT * FROM players WHERE position = 'DEF') SELECT count(*) FROM d"
    )

    assert result.rows[0][0] == 24


def test_rows_are_capped(data: PlayerDataset) -> None:
    result = run_query(data, "SELECT player_id FROM players ORDER BY player_id", row_cap=30)

    assert len(result.rows) == 30
    assert result.truncated is True


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO players (player_id) VALUES (1)",
        "UPDATE players SET price = 0",
        "DELETE FROM players",
        "DROP TABLE players",
        "CREATE TABLE t (x)",
        "ATTACH DATABASE ':memory:' AS other",
        "ATTACH DATABASE '/tmp/escape.db' AS other",
        "PRAGMA table_info(players)",
        "SELECT * FROM pragma_table_info('players')",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE players",
        "SELECT load_extension('x')",
        "",
        "   ",
    ],
)
def test_anything_but_a_single_select_is_rejected(data: PlayerDataset, sql: str) -> None:
    with pytest.raises(QueryRejected):
        run_query(data, sql)

    assert run_query(data, "SELECT count(*) FROM players").rows == ((len(data.rows),),)


def test_a_query_stops_at_the_time_limit(data: PlayerDataset) -> None:
    endless = (
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    )

    with pytest.raises(QueryRejected, match="time limit"):
        run_query(data, endless, time_limit_s=0.2)


def test_queries_run_on_a_copy(data: PlayerDataset) -> None:
    before = data.to_doc()

    with pytest.raises(QueryRejected):
        run_query(data, "DELETE FROM players")

    assert data.to_doc() == before
