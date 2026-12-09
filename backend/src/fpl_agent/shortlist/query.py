"""Read-only SQL over an in-memory copy of the Player dataset (spec R2, ADR 0011).

The curation step writes queries; this runs them. Only a single `SELECT` (a `WITH` that ends in
one is a SELECT) is allowed: SQLite's authorizer refuses every other action, including writes,
ATTACH, PRAGMA and functions outside a short list, before the statement runs. A progress handler
stops a query at the time limit, and at most `row_cap` rows come back.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from fpl_agent.shortlist.dataset import PlayerDataset

TABLE = "players"
TIME_LIMIT_S = 2.0
ROW_CAP = 30  # spec R3: the LLM reads at most 30 result rows a round
_PROGRESS_STEPS = 1000  # SQLite virtual-machine steps between time checks

_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}
_ALLOWED_FUNCTIONS = {
    # aggregates
    "count", "sum", "total", "avg", "min", "max", "group_concat", "string_agg",
    # scalars
    "abs", "round", "coalesce", "ifnull", "nullif", "iif", "lower", "upper", "length",
    "substr", "substring", "instr", "replace", "trim", "ltrim", "rtrim", "typeof", "like",
    "glob", "cast", "printf", "format",
    # window functions
    "row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
    "first_value", "last_value", "nth_value",
}  # fmt: skip


class QueryRejected(ValueError):
    """The query is not a single read-only SELECT, failed, or ran past the time limit."""


@dataclass(frozen=True)
class QueryResult:
    sql: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool  # more rows matched than `row_cap`


def run_query(
    dataset: PlayerDataset,
    sql: str,
    *,
    time_limit_s: float = TIME_LIMIT_S,
    row_cap: int = ROW_CAP,
) -> QueryResult:
    if not sql.strip():
        raise QueryRejected("the query is empty")
    db = _load(dataset)
    try:
        db.set_authorizer(_authorize)
        deadline = time.monotonic() + time_limit_s
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), _PROGRESS_STEPS)
        try:
            cursor = db.execute(sql)
            if cursor.description is None:
                raise QueryRejected("only a SELECT is allowed")
            fetched = cursor.fetchmany(row_cap + 1)
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e):
                raise QueryRejected(
                    f"the query ran past the time limit of {time_limit_s:g}s"
                ) from e
            raise QueryRejected(f"the query failed: {e}") from e
        except (sqlite3.DatabaseError, sqlite3.ProgrammingError, sqlite3.Warning) as e:
            raise QueryRejected(f"the query was refused: {e}") from e
        columns = tuple(d[0] for d in cursor.description)
        return QueryResult(sql, columns, tuple(fetched[:row_cap]), len(fetched) > row_cap)
    finally:
        db.close()


def _authorize(action: int, arg1: str | None, arg2: str | None, *_: Any) -> int:
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _load(dataset: PlayerDataset) -> sqlite3.Connection:
    """A private in-memory copy, so a query can never touch the saved dataset or a file."""
    db = sqlite3.connect(":memory:", check_same_thread=False)
    names = [c.name for c in dataset.columns]
    db.execute(f"CREATE TABLE {TABLE} ({', '.join(_quote(n) for n in names)})")
    marks = ", ".join("?" for _ in names)
    db.executemany(
        f"INSERT INTO {TABLE} VALUES ({marks})",  # noqa: S608 - names come from code
        ([_sql_value(r[n]) for n in names] for r in dataset.rows),
    )
    db.execute("PRAGMA query_only = ON")
    return db


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_value(value: Any) -> Any:
    return int(value) if isinstance(value, bool) else value
