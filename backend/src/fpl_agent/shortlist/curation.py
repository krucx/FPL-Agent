"""Choose Shortlist cards from bounded, auditable SQL results."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from fpl_agent.llm.grounding import Problem, saved_problems
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import TIME_BUDGET_NOTICE, LlmUnavailable, Router
from fpl_agent.shortlist import MAX_CARDS, cards_from_rows, worth_starting
from fpl_agent.shortlist.dataset import LESSON_MARK, RECENT_GAMEWEEKS, PlayerDataset
from fpl_agent.shortlist.query import QueryRejected, run_query
from fpl_agent.snapshot import Snapshot

if TYPE_CHECKING:
    from fpl_agent.workflow.lessons import Lesson
    from fpl_agent.workflow.preferences import Preferences

NODE = "curate_shortlist"
PROMPT = "shortlist-curation"
MAX_ROUNDS = 3
_MIN_CARDS = 5
_MAX_REASON_LENGTH = 180
_NUMBER = re.compile(r"[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+\-−]?\.\d+")
# "GW15", "GW15-16" or "GWs 15 and 16". "and" needs the plural: "GW15 and 16 points" is a claim,
# and so is a number with a unit after it: "next Gameweek 15 points".
_GAMEWEEKS = re.compile(
    r"\b(?:(?:GWs|Gameweeks)\s?(\d+)\s?(?:to|and|&|-|–)\s?(\d+)"
    r"|(?:GW|Gameweek)s?\s?(\d+)(?:[-–](\d+))?)\b"
    r"(?!\.\d|\s?%|\s+(?:projected|points?|pts|goals?|assists?|minutes|starts?|xG|xA)\b)",
    re.IGNORECASE,
)
# "last 5 GWs" or "next 2 Gameweeks": the length of a window the dataset's columns cover.
_WINDOW = re.compile(r"\b(last|next)\s(\d+)\s(?:GWs|Gameweeks)\b", re.IGNORECASE)
# "7.16 points in GW15": a figure the reason gives to one Gameweek.
_GAMEWEEK_FIGURE = re.compile(
    rf"({_NUMBER.pattern})(?:\s+(?:projected|points?|pts|gain|xG|xA|minutes))*"
    r"\s+(?:in|for)\s+(?:GW|Gameweek)\s?(\d+)\b",
    re.IGNORECASE,
)

_QUERY_SCHEMA = {
    "type": "object",
    "properties": {"sql": {"type": "string"}, "last_query": {"type": "boolean"}},
    "required": ["sql", "last_query"],
    "additionalProperties": False,
}
_CITATION_SCHEMA = {
    "type": "object",
    "properties": {"round": {"type": "integer"}, "row": {"type": "integer"}},
    "required": ["round", "row"],
    "additionalProperties": False,
}
_CARDS_SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "player_id": {"type": "integer"},
                    "reason": {"type": "string"},
                    "citations": {"type": "array", "items": _CITATION_SCHEMA},
                },
                "required": ["player_id", "reason", "citations"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["cards"],
    "additionalProperties": False,
}


@dataclass
class Curation:
    queries: list[dict[str, Any]] = field(default_factory=list)
    cards: list[dict[str, object]] | None = None
    notice: str | None = None
    rejected: list[list[str]] = field(default_factory=list)  # why each refused reply failed


def curate_shortlist(
    snap: Snapshot,
    dataset: PlayerDataset,
    router: Router | None,
    *,
    preferences: Preferences,
    lessons: list[Lesson],
    bans: list[int],
    prompt_version: str | None = None,
) -> Curation:
    """Keep completed query rounds even if curation ultimately falls back to code."""
    curation = Curation()
    eligible = {
        row["player_id"]
        for row in dataset.rows
        if row["in_pool"] or (worth_starting(row) and row["player_id"] not in bans)
    }
    if not eligible:
        return curation
    if router is None:
        return Curation(notice=TIME_BUDGET_NOTICE)
    if NODE not in router.config.nodes:
        return Curation(notice="No provider is configured for Shortlist curation.")
    context = {
        "columns": dataset.describe(),
        "strategy": json.dumps(preferences.strategy),
        "bets": json.dumps(
            [bet.model_dump() for bet in preferences.conviction_bets if bet.active(snap.gameweek)]
        ),
        "lessons": json.dumps(
            [
                f"{lesson.note or lesson.id} {LESSON_MARK}"
                for lesson in lessons
                if lesson.applies(snap.gameweek)
            ]
        ),
    }
    try:
        prompt = load_prompt(PROMPT, prompt_version)

        def ask(
            task: str,
            schema: dict[str, Any],
            validator: Callable[[Any], list[str]] | None = None,
        ) -> Any:
            user, system = prompt.render(
                {
                    **context,
                    "task": task,
                    "results": json.dumps(_numbered(curation.queries)),
                }
            )
            return router.call(
                NODE,
                user,
                system=system,
                schema=schema,
                prompt_name=prompt.name,
                prompt_version=f"{prompt.name}-{prompt.version}",
                grounding_retry_template=prompt.grounding_retry_template,
                validator=validator,
            ).data

        for round_number in range(1, MAX_ROUNDS + 1):
            request = ask(
                f"Write query {round_number} of up to {MAX_ROUNDS} and set last_query.",
                _QUERY_SCHEMA,
            )
            sql = request["sql"]
            try:
                result = asdict(run_query(dataset, sql))
            except QueryRejected as error:
                curation.queries.append({"sql": sql, "error": str(error)})
                curation.notice = "The query runner refused a Shortlist query."
                return curation
            try:
                json.dumps(result, allow_nan=False)
            except (TypeError, ValueError):
                curation.queries.append({"sql": sql, "error": "Unsupported result values."})
                curation.notice = "A Shortlist query returned unsupported values."
                return curation
            curation.queries.append(result)
            if request["last_query"]:
                break

        def validate(data: dict[str, Any]) -> list[str]:
            problems = _card_problems(data["cards"], eligible, curation.queries, dataset)
            if problems:
                curation.rejected.append(saved_problems(problems))
            return problems

        picks = ask(
            "Select and rank the Shortlist cards using the query results.",
            _CARDS_SCHEMA,
            validator=validate,
        )["cards"]
        cards = cards_from_rows(snap, [dataset.row(p["player_id"]) for p in picks], dataset.horizon)
        curation.cards = [
            {
                **card,
                "picked_by": "llm",
                "reason": pick["reason"].strip(),
                "citations": pick["citations"],
            }
            for card, pick in zip(cards, picks, strict=True)
        ]
    except LlmUnavailable as error:
        curation.notice = str(error)
    except (OSError, ValueError):
        curation.notice = "Shortlist curation could not use its prompt or query results."
    return curation


def _numbered(queries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The results with each round and row numbered, so a citation is read and never counted."""
    return [
        {
            "round": round_number,
            **query,
            "columns": ["row", *query["columns"]],
            "rows": [[i, *row] for i, row in enumerate(query["rows"], 1)],
        }
        for round_number, query in enumerate(queries, 1)
    ]


def _card_problems(
    picks: list[dict[str, Any]],
    eligible: set[int],
    queries: list[dict[str, Any]],
    dataset: PlayerDataset,
) -> list[str]:
    """Every problem at once: the model gets one retry to fix them all."""
    problems: list[str] = []
    if not min(_MIN_CARDS, len(eligible)) <= len(picks) <= MAX_CARDS:
        problems.append(
            Problem(
                "card_count",
                "Return 5 to 10 cards, or all eligible players if there are fewer than 5.",
            )
        )
    ids = [pick["player_id"] for pick in picks]
    if len(set(ids)) != len(ids) or not set(ids) <= eligible:
        problems.append(
            Problem(
                "ineligible_player",
                "Use distinct players from the Candidate pool or eligible bench.",
            )
        )
    for pick in picks:
        problems.extend(_pick_problems(pick, queries, dataset))
    return problems


def _pick_problems(
    pick: dict[str, Any], queries: list[dict[str, Any]], dataset: PlayerDataset
) -> list[str]:
    pid = pick["player_id"]
    gameweeks = dataset.gameweek_columns()
    windows = {"last": RECENT_GAMEWEEKS, "next": dataset.horizon}
    problems: list[str] = []
    numbers: set[Decimal] = set()
    by_gameweek: dict[int, set[Decimal]] = {}
    cited: list[str] = []
    has_player_row = False
    for citation in pick["citations"]:
        round_number, row_number = int(citation["round"]), int(citation["row"])
        if not 1 <= round_number <= len(queries):
            message = f"Player {pid} cites a query round that did not run."
            problems.append(Problem("unknown_round", message))
            continue
        query = queries[round_number - 1]
        if not 1 <= row_number <= len(query["rows"]):
            message = f"Player {pid} cites a row that was not returned."
            problems.append(Problem("unknown_row", message))
            continue
        row = query["rows"][row_number - 1]
        for column, value in zip(query["columns"], row, strict=True):
            found = _numbers(str(value))
            numbers |= found
            if column in gameweeks:
                by_gameweek.setdefault(gameweeks[column], set()).update(found)
            if column == "player_id":
                has_player_row |= value == pid
                cited.append(f"round {round_number} row {row_number} is {value}")
    if not has_player_row:
        where = f"; {', '.join(cited)}" if cited else ""
        message = f"Player {pid} must cite a row with his player_id{where}."
        problems.append(Problem("wrong_player_row", message))
    reason = pick["reason"].strip()
    if not reason or len(reason) > _MAX_REASON_LENGTH:
        message = f"Player {pid} needs a short reason of at most {_MAX_REASON_LENGTH} characters."
        problems.append(Problem("reason_length", message))
    named = {int(n) for match in _GAMEWEEKS.findall(reason) for n in match if n}
    if unknown := sorted(named - by_gameweek.keys()):
        message = f"Player {pid}'s reason names Gameweeks with no cited column: {_listed(unknown)}."
        problems.append(Problem("gameweek_not_cited", message))
    for figure, gameweek in _GAMEWEEK_FIGURE.findall(reason):
        if int(gameweek) in by_gameweek and not _numbers(figure) <= by_gameweek[int(gameweek)]:
            message = (
                f"Player {pid}'s reason gives {figure} to GW{gameweek}, which is not its value."
            )
            problems.append(Problem("wrong_gameweek_figure", message))
    claims = _GAMEWEEKS.sub(" ", reason)
    claims = _WINDOW.sub(
        lambda m: " " if int(m[2]) == windows[m[1].lower()] else m[0],
        claims,
    )
    if missing := sorted(_numbers(claims) - numbers):
        message = (
            f"Player {pid}'s reason uses numbers missing from the cited rows: {_listed(missing)}."
        )
        problems.append(Problem("number_not_cited", message))
    return problems


def _listed(values: Sequence[object]) -> str:
    return ", ".join(str(value) for value in values)


def _numbers(text: str) -> set[Decimal]:
    return {Decimal(s.replace(",", "").replace("−", "-")) for s in _NUMBER.findall(text)}
