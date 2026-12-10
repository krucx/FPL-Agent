"""The Player dataset (spec Q1) and the Candidate pool (spec H1, A8).

Python turns the Run's Snapshot, Projections, Lessons and expert views into one row of derived
facts per player, owned players included. Hard rules decide the Candidate pool before any query
runs: a row is in the pool only when the player could be bought this Gameweek. The dataset is
saved with the Run so every card can be audited, and the curation step queries a copy of it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fpl_agent.plan import Projection, Team
from fpl_agent.snapshot import Snapshot

if TYPE_CHECKING:
    from fpl_agent.workflow.lessons import Lesson

RECENT_GAMEWEEKS = 5
DOUBTFUL_MIN_CHANCE = 75  # spec A8: a doubtful player stays in the pool from this chance up
UNAVAILABLE = frozenset("isun")  # injured, suspended, unavailable, not in the squad
LESSON_MARK = "(already in the numbers)"  # spec D6: a Lesson is applied once, by Projections

# (column, FPL live stat, description); the column gets a 1..5 suffix and a total.
RECENT_STATS = (
    ("points", "total_points", "FPL points"),
    ("minutes", "minutes", "minutes played"),
    ("starts", "starts", "starts (1 when he started)"),
    ("xg", "expected_goals", "expected goals"),
    ("xa", "expected_assists", "expected assists"),
    ("goals_conceded", "goals_conceded", "goals conceded while he played"),
    ("xgc", "expected_goals_conceded", "expected goals conceded while he played"),
)

_GAMEWEEK_LABEL = re.compile(r"\bGW(\d+)\b")  # how `_columns` names a column's Gameweek
COUNTED_STATS = frozenset({"points", "minutes", "starts", "goals_conceded"})


@dataclass(frozen=True)
class Column:
    name: str
    description: str


@dataclass(frozen=True)
class ExpertBacking:
    """Checked expert views on one player (filled by the research step, spec D4 and R5)."""

    count: int
    summary: str | None = None
    newest_date: str | None = None


@dataclass(frozen=True)
class PlayerDataset:
    gameweek: int
    columns: tuple[Column, ...]
    rows: tuple[dict[str, Any], ...]
    _by_id: dict[int, dict[str, Any]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_id", {int(r["player_id"]): r for r in self.rows})

    @property
    def horizon(self) -> int:
        """How many Horizon Gameweeks the projection columns cover."""
        return sum(1 for c in self.columns if c.name.startswith("proj_gw_"))

    def gameweek_columns(self) -> dict[str, int]:
        """The columns that hold one Gameweek's figures, with that Gameweek."""
        labels = {c.name: _GAMEWEEK_LABEL.search(c.description) for c in self.columns}
        return {name: int(label.group(1)) for name, label in labels.items() if label}

    def row(self, player_id: int) -> dict[str, Any]:
        return self._by_id[player_id]

    def pool(self) -> list[dict[str, Any]]:
        """The Candidate pool: players who could be bought this Gameweek."""
        return [r for r in self.rows if r["in_pool"]]

    def describe(self) -> str:
        """The column list and meanings the curation LLM is given instead of the rows."""
        lines = [
            f"Table `players`: one row per FPL player for Gameweek {self.gameweek}.",
            *(f"- {c.name}: {c.description}" for c in self.columns),
        ]
        return "\n".join(lines)

    def to_doc(self) -> dict[str, Any]:
        """The saved form: columns once, then each row as a list in column order."""
        names = [c.name for c in self.columns]
        return {
            "gameweek": self.gameweek,
            "columns": [{"name": c.name, "description": c.description} for c in self.columns],
            "rows": [[r[n] for n in names] for r in self.rows],
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any]) -> PlayerDataset:
        columns = tuple(Column(c["name"], c["description"]) for c in doc["columns"])
        names = [c.name for c in columns]
        rows = tuple(dict(zip(names, values, strict=True)) for values in doc["rows"])
        return cls(int(doc["gameweek"]), columns, rows)


def build_player_dataset(
    snap: Snapshot,
    team: Team,
    projections: Mapping[int, Projection],
    *,
    bans: Collection[int] = (),
    rejected: Collection[int] = (),
    locks: Collection[int] = (),
    lessons: Iterable[Lesson] = (),
    experts: Mapping[int, ExpertBacking] | None = None,
) -> PlayerDataset:
    """One row per player; `projections` already include the Lessons (they act once)."""
    # Imported here: the workflow package imports the Shortlist.
    from fpl_agent.workflow.lessons import lesson_effects

    boot = snap.bootstrap
    elements = {int(p["id"]): p for p in boot["elements"]}
    clubs = {int(t["id"]): t for t in boot["teams"]}
    positions = {
        int(t["id"]): t.get("singular_name_short") or str(t["id"]) for t in boot["element_types"]
    }
    gameweeks = _horizon(snap, projections)
    recent = _recent_gameweeks(snap)
    stats = _recent_stats(snap, recent)
    club_form = _club_form(snap, recent)
    fixtures = _horizon_fixtures(snap, gameweeks)
    effects = lesson_effects(list(lessons), snap)
    selling = {p.player_id: p.selling_price for p in team.players}
    starting = _estimated_starting_xi(snap, list(selling), projections)
    totals = {pid: _total(projections, pid) for pid in elements}
    club_counts: dict[int, int] = {}
    for pid in selling:
        club = int(elements[pid]["team"])
        club_counts[club] = club_counts.get(club, 0) + 1
    lock_set = set(locks)
    sellable = [pid for pid in selling if pid not in lock_set]
    experts = experts or {}

    rows = []
    for pid, p in elements.items():
        club = int(p["team"])
        price = int(p["now_cost"])
        owned = pid in selling
        replace_id, gain, blocked = None, None, None
        if not owned:
            replace_id, gain, blocked = _best_replacement(
                p,
                sellable,
                elements,
                selling,
                team.bank,
                club_counts,
                snap.rules.team_limit,
                totals,
            )
        reason = _excluded_reason(
            p, owned=owned, bans=bans, rejected=rejected, locks=locks, blocked=blocked
        )
        proj = projections.get(pid)
        row: dict[str, Any] = {
            "player_id": pid,
            "name": p["web_name"],
            "club": clubs[club]["short_name"],
            "position": positions[int(p["element_type"])],
            "price": price / 10,
            "ownership_pct": _float(p.get("selected_by_percent")),
            "price_change_gw": _float(p.get("cost_change_event")) / 10,
            "status": p.get("status") or "a",
            "chance_of_playing": p.get("chance_of_playing_next_round"),
            "has_news": bool(p.get("news")),
        }
        for i, gw in enumerate(gameweeks, 1):
            row[f"proj_gw_{i}"] = round(proj.by_gameweek.get(gw, 0.0), 2) if proj else 0.0
        row["proj_total"] = round(totals[pid], 2)
        row["projected_gain"] = None if gain is None else round(gain, 2)
        row["replaces_id"] = replace_id
        row["replaces_name"] = None if replace_id is None else elements[replace_id]["web_name"]
        mine = stats.get(pid, {})
        for column, _, _ in RECENT_STATS:
            values = [mine.get(gw, {}).get(column) for gw in recent]
            values += [None] * (RECENT_GAMEWEEKS - len(values))
            for i, value in enumerate(values, 1):
                row[f"{column}_{i}"] = value
            known = [v for v in values if v is not None]
            row[f"{column}_total"] = round(sum(known), 2) if known else None
        matches = fixtures.get(club, {})
        for i, gw in enumerate(gameweeks, 1):
            games = matches.get(gw, [])
            row[f"opponents_{i}"] = ", ".join(clubs[o]["short_name"] for o, _, _ in games) or None
            row[f"home_away_{i}"] = ", ".join("H" if h else "A" for _, h, _ in games) or None
            row[f"difficulty_{i}"] = (
                round(sum(d for _, _, d in games) / len(games), 2) if games else None
            )
        row["fixture_run_score"] = (
            round(
                sum(6 - d for gw in gameweeks for _, _, d in matches.get(gw, [])) / len(gameweeks),
                2,
            )
            if gameweeks
            else None
        )
        goals_for, goals_against, clean_sheet_rate = club_form.get(club, (None, None, None))
        row["club_goals_for_5"] = goals_for
        row["club_goals_against_5"] = goals_against
        row["club_clean_sheet_rate_5"] = clean_sheet_rate
        factor, applied = effects.get(pid, (1.0, []))
        row["lesson_factor"] = round(factor, 4)
        row["lesson_note"] = (
            " ".join(f"{le.note or le.id} {LESSON_MARK}" for le in applied) if applied else None
        )
        backing = experts.get(pid)
        row["expert_count"] = backing.count if backing else 0
        row["expert_summary"] = backing.summary if backing else None
        row["expert_newest_date"] = backing.newest_date if backing else None
        row["owned"] = owned
        row["locked"] = pid in lock_set
        row["in_starting_xi"] = (pid in starting) if owned else None
        row["in_pool"] = reason is None
        row["excluded_reason"] = reason
        rows.append(row)
    return PlayerDataset(snap.gameweek, _columns(gameweeks, recent, positions), tuple(rows))


def _excluded_reason(
    p: Mapping[str, Any],
    *,
    owned: bool,
    bans: Collection[int],
    rejected: Collection[int],
    locks: Collection[int],
    blocked: str | None,
) -> str | None:
    pid = int(p["id"])
    status = p.get("status") or "a"
    chance = p.get("chance_of_playing_next_round")
    if owned:
        return "owned"
    if pid in locks:
        return "locked"  # already in the Plan, so never a card
    if pid in bans:
        return "banned"
    if pid in rejected:
        return "rejected"
    if status in UNAVAILABLE:
        return "unavailable"
    if not fit_to_play(status, chance):
        return "doubtful"
    return blocked


def fit_to_play(status: str, chance: int | None) -> bool:
    """Available by FPL status; a doubtful player only with a chance of at least 75% (A8)."""
    if status in UNAVAILABLE:
        return False
    return status != "d" or (chance is not None and chance >= DOUBTFUL_MIN_CHANCE)


def _best_replacement(
    p: Mapping[str, Any],
    sellable: list[int],
    elements: Mapping[int, Mapping[str, Any]],
    selling: Mapping[int, int],
    bank: int,
    club_counts: Mapping[int, int],
    team_limit: int,
    totals: Mapping[int, float],
) -> tuple[int | None, float | None, str | None]:
    """The owned player in the same position whose sale gives the best gain, if any can be sold
    for him: the bank plus that sale must cover his price, and his club must stay in the limit.
    Returns (replaced id, gain, why none can be) ."""
    club = int(p["team"])
    same_position = [o for o in sellable if elements[o]["element_type"] == p["element_type"]]
    if not same_position:
        return None, None, "no_sale"
    affordable = [o for o in same_position if int(p["now_cost"]) <= bank + selling[o]]
    if not affordable:
        return None, None, "unaffordable"
    fits = [
        o
        for o in affordable
        if club_counts.get(club, 0) - (int(elements[o]["team"]) == club) < team_limit
    ]
    if not fits:
        return None, None, "club_limit"
    best = min(fits, key=lambda o: (totals[o], o))
    return best, totals[int(p["id"])] - totals[best], None


def _total(projections: Mapping[int, Projection], pid: int) -> float:
    proj = projections.get(pid)
    return proj.total if proj else 0.0


def _horizon(snap: Snapshot, projections: Mapping[int, Projection]) -> list[int]:
    gws: set[int] = set()
    for proj in projections.values():
        gws.update(proj.by_gameweek)
    return sorted(gws) or [snap.gameweek]


def _recent_gameweeks(snap: Snapshot) -> list[int]:
    """The last finished, confirmed Gameweeks before this one, newest first."""
    finished = sorted(
        int(e["id"])
        for e in snap.bootstrap["events"]
        if e.get("finished") and e.get("data_checked", True) and int(e["id"]) < snap.gameweek
    )
    return list(reversed(finished[-RECENT_GAMEWEEKS:]))


def _recent_stats(snap: Snapshot, recent: list[int]) -> dict[int, dict[int, dict[str, float]]]:
    """player -> Gameweek -> stat, from the live responses the Data stage fetched."""
    out: dict[int, dict[int, dict[str, float]]] = {}
    for gw in recent:
        response = snap.responses.get(f"/event/{gw}/live/")
        if response is None:
            continue
        for element in response.body.get("elements", []):
            raw = element.get("stats", {})
            values: dict[str, float] = {}
            for column, key, _ in RECENT_STATS:
                if raw.get(key) is not None:
                    number = float(raw[key])
                    values[column] = int(number) if column in COUNTED_STATS else number
            out.setdefault(int(element["id"]), {})[gw] = values
    return out


def _club_form(snap: Snapshot, recent: list[int]) -> dict[int, tuple[int, int, float]]:
    """club -> goals for, goals against and clean-sheet rate in the recent finished matches."""
    tally: dict[int, list[int]] = {}  # club -> [for, against, matches, clean sheets]
    for f in snap.fixtures:
        if f.get("event") not in recent or not f.get("finished"):
            continue
        if f.get("team_h_score") is None or f.get("team_a_score") is None:
            continue
        for club, scored, conceded in (
            (f["team_h"], f["team_h_score"], f["team_a_score"]),
            (f["team_a"], f["team_a_score"], f["team_h_score"]),
        ):
            t = tally.setdefault(int(club), [0, 0, 0, 0])
            t[0] += int(scored)
            t[1] += int(conceded)
            t[2] += 1
            t[3] += int(conceded) == 0
    return {club: (t[0], t[1], round(t[3] / t[2], 3)) for club, t in tally.items()}


def _horizon_fixtures(
    snap: Snapshot, gameweeks: list[int]
) -> dict[int, dict[int, list[tuple[int, bool, int]]]]:
    """club -> Gameweek -> (opponent, at home, difficulty) for each match."""
    out: dict[int, dict[int, list[tuple[int, bool, int]]]] = {}
    for f in sorted(snap.fixtures, key=lambda f: (f.get("kickoff_time") or "", f.get("id", 0))):
        gw = f.get("event")
        if gw not in gameweeks:
            continue
        for club, home in ((f["team_h"], True), (f["team_a"], False)):
            opponent = f["team_a"] if home else f["team_h"]
            difficulty = f["team_h_difficulty"] if home else f["team_a_difficulty"]
            out.setdefault(int(club), {}).setdefault(gw, []).append(
                (int(opponent), home, int(difficulty))
            )
    return out


def _estimated_starting_xi(
    snap: Snapshot, owned: list[int], projections: Mapping[int, Projection]
) -> set[int]:
    """The owned players a best XI for the next Gameweek would start, within FPL's formation
    bounds. The Run does not read the owner's real line-up, so this is an estimate."""
    elements = {int(p["id"]): p for p in snap.bootstrap["elements"]}
    positions = {int(t["id"]): t for t in snap.bootstrap["element_types"]}

    def next_points(pid: int) -> float:
        proj = projections.get(pid)
        return proj.by_gameweek.get(snap.gameweek, 0.0) if proj else 0.0

    ranked = sorted(owned, key=lambda pid: (-next_points(pid), pid))
    starting: set[int] = set()
    for pos, bounds in positions.items():
        eligible = [pid for pid in ranked if int(elements[pid]["element_type"]) == pos]
        starting.update(eligible[: int(bounds["squad_min_play"])])
    limits = {pos: int(bounds["squad_max_play"]) for pos, bounds in positions.items()}
    counts = {
        pos: sum(int(elements[pid]["element_type"]) == pos for pid in starting) for pos in positions
    }
    for pid in ranked:
        if len(starting) >= snap.rules.squad_play:
            break
        pos = int(elements[pid]["element_type"])
        if pid not in starting and counts[pos] < limits[pos]:
            starting.add(pid)
            counts[pos] += 1
    return starting


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _columns(
    gameweeks: list[int], recent: list[int], positions: Mapping[int, str]
) -> tuple[Column, ...]:
    def recent_label(i: int) -> str:
        if i <= len(recent):
            return f"GW{recent[i - 1]}"
        return "no finished Gameweek; always null"

    cols = [
        Column("player_id", "FPL player id"),
        Column("name", "the player's FPL short name"),
        Column("club", "club short name, for example ARS"),
        Column("position", "FPL position: " + ", ".join(positions[k] for k in sorted(positions))),
        Column("price", "current price in £m"),
        Column("ownership_pct", "percentage of FPL managers who own him"),
        Column("price_change_gw", "price change this Gameweek in £m"),
        Column("status", "FPL status: a available, d doubtful, i injured, s suspended, "
               "u unavailable, n not in the squad"),
        Column("chance_of_playing", "FPL chance of playing next round in percent; null when "
               "FPL gives none"),
        Column("has_news", "1 when FPL shows a news item about him"),
    ]  # fmt: skip
    for i, gw in enumerate(gameweeks, 1):
        cols.append(Column(f"proj_gw_{i}", f"projected points in Horizon Gameweek {i} (GW{gw})"))
    cols += [
        Column("proj_total", f"projected points over the {len(gameweeks)}-Gameweek Horizon"),
        Column("projected_gain", "Horizon projected points gained over the owned player he "
               "would replace (same position, best gain); null when owned or none can be sold "
               "for him"),
        Column("replaces_id", "player_id of the owned player he would replace"),
        Column("replaces_name", "name of the owned player he would replace"),
    ]  # fmt: skip
    for column, _, meaning in RECENT_STATS:
        for i in range(1, RECENT_GAMEWEEKS + 1):
            cols.append(
                Column(
                    f"{column}_{i}",
                    f"{meaning} in the {_ordinal(i)} most recent finished Gameweek "
                    f"({recent_label(i)}); null when unknown",
                )
            )
        cols.append(
            Column(f"{column}_total", f"{meaning} over the last {RECENT_GAMEWEEKS} finished "
                   "Gameweeks; null when unknown")
        )  # fmt: skip
    for i, gw in enumerate(gameweeks, 1):
        cols += [
            Column(f"opponents_{i}", f"opponent clubs in GW{gw}, comma separated; null in a "
                   "blank Gameweek"),
            Column(f"home_away_{i}", f"H or A for each GW{gw} match, in the same order"),
            Column(f"difficulty_{i}", f"FPL fixture difficulty in GW{gw}, 1 easiest to 5 "
                   "hardest; the mean in a double Gameweek; null in a blank Gameweek"),
        ]  # fmt: skip
    cols += [
        Column("fixture_run_score", "Horizon fixture score: the sum of (6 minus difficulty) "
               "over every Horizon match, divided by the Horizon length; higher means easier "
               "and more matches"),
        Column("club_goals_for_5", f"his club's goals scored in the last {RECENT_GAMEWEEKS} "
               "finished Gameweeks"),
        Column("club_goals_against_5", f"his club's goals conceded in the last "
               f"{RECENT_GAMEWEEKS} finished Gameweeks"),
        Column("club_clean_sheet_rate_5", "share of his club's matches without conceding in "
               f"the last {RECENT_GAMEWEEKS} finished Gameweeks, 0 to 1"),
        Column("lesson_factor", "Lesson multiplier already applied to his projections; 1 when "
               "none applies"),
        Column("lesson_note", f"the Lessons behind lesson_factor in plain words, marked "
               f"{LESSON_MARK}; do not add them again"),
        Column("expert_count", "number of independent experts backing him this Gameweek"),
        Column("expert_summary", "short summary of the experts' checked reasons"),
        Column("expert_newest_date", "date of the newest expert source, YYYY-MM-DD"),
        Column("owned", "1 when he is in the owner's squad"),
        Column("locked", "1 when the owner locked him: he is already in the Plan, so owned "
               "and locked players are never sold and never cards"),
        Column("in_starting_xi", "for owned players, 1 when the estimated best XI starts him; "
               "null for others"),
        Column("in_pool", "1 when he is in the Candidate pool: could be bought this Gameweek"),
        Column("excluded_reason", "why he is not in the Candidate pool: owned, locked, banned, "
               "rejected, unavailable, doubtful, no_sale (every owned player in his position is "
               "locked), unaffordable or club_limit; null when in it"),
    ]  # fmt: skip
    return tuple(cols)


def _ordinal(i: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(i, f"{i}th")
