"""The review flow: build a Plan for the owner, check it is still valid, edit it, record Approval.

The review of a Run reads what the Run kept (its Snapshot and account), so a revisit never reads
FPL. The checks before Approval and Apply read FPL live, show every difference in prices,
availability and the squad, and recheck the Plan on the new data.

Approval only validates and records the owner's decision; nothing is written to FPL here. Apply
is a separate confirmation (fpl_agent.review.apply). Plans are kept in memory for the life of
the server, keyed by a content hash, and persisted in `review-state.json`.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from fpl_agent.chips import ChipReport, UsedChip, advise, label, load_used_chips
from fpl_agent.fpl_client import FplResponse
from fpl_agent.llm.grounding import check_grounding
from fpl_agent.plan import (
    LocksClashError,
    OwnedPlayer,
    Plan,
    PlanRules,
    Projection,
    Team,
    Transfer,
    make_plan,
    project,
)
from fpl_agent.prior import PlayerPrior
from fpl_agent.review.checklist import build_checklist
from fpl_agent.review.view import (
    Squad,
    current_team_view,
    fixture_grid,
    plan_view,
    replacement_insights,
    swap_candidates,
)
from fpl_agent.rules import gameweek_window, is_final
from fpl_agent.run_data import RunData
from fpl_agent.shortlist.dataset import fit_to_play
from fpl_agent.snapshot import GameweekNotOpenError, Snapshot, not_open_message
from fpl_agent.workflow.store import AgentStore


class NoSnapshotError(Exception):
    """Current FPL data or the owner's team data is unavailable for review."""


class UnknownPlanError(KeyError):
    pass


class EditError(ValueError):
    """The requested edit cannot hold; the message says why."""


class ChipError(ValueError):
    """The chip confirmation does not match what the Plan recommends."""


class ApprovalBudgetError(ValueError):
    """The saved Plan has a negative Bank after."""


class StalePlanError(Exception):
    def __init__(self, reasons: list[str], found: dict[str, Any] | None = None) -> None:
        self.reasons = reasons
        # The recheck on the data that showed them, when there was one (`refresh`).
        self.found = found or {}
        super().__init__("; ".join(reasons))


READING_FPL = "Reading FPL's latest prices and fixtures…"
CHECKING_TEAM = "Checking your team against FPL…"


@dataclass(frozen=True)
class CurrentFpl:
    """FPL's current data, read once for one check of a Plan."""

    snapshot: Snapshot
    team: Team | None


def _no_step(_text: str) -> None:
    """Progress is not reported."""


# id -> (status, cost, chance of playing)
Signature = dict[int, tuple[str, int, int | None]]


@dataclass(frozen=True)
class _Record:
    plan: Plan
    rules: PlanRules
    snap: Snapshot
    team: Team
    captain_override: int | None
    signature: Signature  # what FPL said about each player when the Plan was made
    chip: str | None = None  # the chip recommended with this Plan; played only if confirmed
    chip_warnings: tuple[str, ...] = ()
    vice_override: int | None = None
    original_plan: Plan | None = None
    undo_plan: Plan | None = None
    edited: bool = False
    lock_sources: dict[int, str] | None = None
    ban_sources: dict[int, str] | None = None
    bench_boost_scored: bool = False
    undo_bench_boost_scored: bool = False
    original_chip: str | None = None
    undo_chip: str | None = None
    manual_edits: bool = False
    undo_manual_edits: bool = False
    # FPL differences adopted by a check, listed until the Plan is approved.
    changes: tuple[str, ...] = ()


# Review fields computed from the Snapshot alone, by name; a new review gets them all.
DERIVED_VIEW_FIELDS: dict[str, Callable[[Squad], Any]] = {
    "replacement_insights": replacement_insights,
}


class Backfill(NamedTuple):
    """One fix for a saved review from an older version: `needs` says whether it lacks something,
    `apply` adds it in place from the record's own Snapshot. `apply` may reach into the plan's
    players (the Plan id is the record's, so it does not change). Add new ones to BACKFILLS."""

    needs: Callable[[dict[str, Any]], bool]
    apply: Callable[[dict[str, Any], Squad], None]


def top_level_backfill(name: str) -> Backfill:
    return Backfill(
        lambda review: name not in review,
        lambda review, sq: review.__setitem__(name, DERIVED_VIEW_FIELDS[name](sq)),
    )


def _fill_current_prices(node: Any, sq: Squad) -> None:
    """Set `current_price` on every player card (a dict with an id and a price) under `node`."""
    if isinstance(node, dict):
        if "price" in node and "position" in node:
            player = sq.players.get(node.get("id"))
            if player is not None and "current_price" not in node:
                node["current_price"] = player["now_cost"]
        for value in node.values():
            _fill_current_prices(value, sq)
    elif isinstance(node, list):
        for value in node:
            _fill_current_prices(value, sq)


def _needs_current_prices(review: dict[str, Any]) -> bool:
    cards = [
        *review.get("current_team", {}).get("xi", []),
        *review.get("current_team", {}).get("bench", []),
        *review.get("plan", {}).get("xi", []),
        *review.get("plan", {}).get("bench", []),
    ]
    return any("current_price" not in card for card in cards)


def _backfill_current_prices(review: dict[str, Any], sq: Squad) -> None:
    for name in ("current_team", "plan"):
        _fill_current_prices(review.get(name), sq)


BACKFILLS: list[Backfill] = [
    *(top_level_backfill(name) for name in DERIVED_VIEW_FIELDS),
    Backfill(_needs_current_prices, _backfill_current_prices),
]


def load_team(path: Path) -> tuple[Team, int | None, int | None]:
    """The owner's team file: bank, free_transfers, players and optional captains."""
    try:
        doc = json.loads(path.read_text())
    except FileNotFoundError as e:
        raise NoSnapshotError(f"no team file at {path}") from e
    team = Team(
        tuple(OwnedPlayer(p["id"], p["selling_price"]) for p in doc["players"]),
        doc["bank"],
        doc["free_transfers"],
    )
    return team, doc.get("captain"), doc.get("vice_captain")


class ReviewService:
    def __init__(
        self,
        data_dir: Path,
        *,
        rules: Callable[[], PlanRules] = PlanRules,
        used_chips: Callable[[], list[UsedChip] | None] | None = None,
        fetch_account: Callable[[], tuple[Team, int | None, int | None, list[UsedChip] | None]]
        | None = None,
        dry_run: bool = True,
        transfers_write_verified: bool = False,
        fallbacks: list[str] | Callable[[], list[str]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        fetch_snapshot: Callable[[], Snapshot] | None = None,
        latest_run_id: Callable[[], str | None] = lambda: None,
        # The owner's current squad alone (no Chip history): what an Approval check compares.
        fetch_team: Callable[[], Team] | None = None,
        # FPL read anew, never from a cache: for the checks before Approval and Apply.
        fetch_live: Callable[[], Snapshot] | None = None,
        # What the current Run kept, while its Gameweek is open; None without such a Run.
        run_data: Callable[[], RunData | None] = lambda: None,
    ) -> None:
        self._dir = Path(data_dir)
        self._rules = rules
        # The seam for sign-in (#12): the signed-in my-team endpoint can supply used chips.
        self._used_chips = used_chips or (lambda: load_used_chips(self._dir / "team.json"))
        self._fetch_account = fetch_account
        self._dry_run = dry_run
        self._transfers_write_verified = transfers_write_verified
        static = [] if callable(fallbacks) else list(fallbacks or [])
        self._fallbacks = fallbacks if callable(fallbacks) else lambda: static
        self._now = now
        self._fetch_snapshot = fetch_snapshot
        self._fetch_team = fetch_team or (lambda: self._team_data()[0])
        self._latest_run_id = latest_run_id
        self._fetch_live = fetch_live or fetch_snapshot
        self._run_data = run_data
        # The Run Snapshot the cached review was built from (a check may since have updated it).
        self._built_from: str | None = None
        self._records: dict[str, _Record] = {}
        self._approved: set[tuple[str, str | None]] = set()
        self._state_lock = threading.RLock()
        self._state_path = self._dir / "review-state.json"
        self._cached_review: dict[str, Any] | None = None
        self._state_run_id: str | None = None
        self._load_state()

    def _project(self, snap: Snapshot, horizon: int, risk_aversion: float) -> dict[int, Projection]:
        store = AgentStore(self._dir / "agent.db")
        return project(
            snap,
            horizon,
            risk_aversion,
            minutes_from_starts=bool(store.get_setting("projection_minutes_from_starts", True)),
            team_strength=bool(store.get_setting("projection_team_strength", False)),
            strength_blend_weight=float(store.get_setting("projection_strength_blend_weight", 0.5)),
        )

    # ---- open -----------------------------------------------------------------------------

    def review(self) -> dict[str, Any]:
        with self._state_lock:
            return self._review()

    def prepare(self) -> bool:
        """Open the review ahead of the owner (#181), only from what the Run kept: without
        its signed-in read that would mean reading FPL, so nothing is done."""
        with self._state_lock:
            run = self._run_data()
            if run is None or run.account is None:
                return False
            self._review()
            return True

    def _review(self) -> dict[str, Any]:
        current_run_id = self._latest_run_id()
        if self._cached_review is not None and current_run_id != self._state_run_id:
            self.invalidate()
        if self._cached_review is not None and self._cached_expired():
            # The Plan's Gameweek is locked now; it is replaced by one for the next Gameweek.
            self.invalidate()
        self._state_run_id = current_run_id
        run = self._run_data()
        built_from = None if run is None else run.snapshot.taken_at.isoformat()
        current_snapshot: Snapshot | None = None
        if self._cached_review is not None:
            if run is None:
                current_snapshot = self._latest()
            current_record = self._records.get(self._cached_review["plan"]["id"])
            if current_record is not None and (
                self._built_from == built_from
                if run is not None
                else current_record.snap == current_snapshot
            ):
                cached = deepcopy(self._cached_review)
                cached["dry_run"] = self._dry_run
                cached["transfers_write_verified"] = self._transfers_write_verified
                return cached
            self.invalidate()
        if run is None:
            snap = current_snapshot or self._latest()
            team, cap, vice, used_chips = self._team_data()
        else:
            snap, team = run.snapshot, run.team
            if run.account is None:
                _, cap, vice, used_chips = self._team_data()
            else:
                cap, vice = run.account.captain, run.account.vice_captain
                used_chips = run.account.used_chips
        rules = self._rules()
        sq = Squad(snap, self._project(snap, rules.horizon, rules.risk_aversion))
        chips = self._chip_advice(snap, team, used_chips, sq.proj)
        chip = chips.recommended.name if chips.recommended else None
        plan = make_plan(snap, team, rules, projections=sq.proj, chip=chip)
        lock_sources, ban_sources = self._constraint_sources(snap, rules)
        record = _Record(
            plan,
            rules,
            snap,
            team,
            None,
            self._signature(snap, plan, team),
            chip,
            chips.warnings,
            lock_sources=lock_sources,
            ban_sources=ban_sources,
            bench_boost_scored=chip == "bboost",
            original_chip=chip,
        )
        self._built_from = built_from
        # Saved once, with the whole review: the state file carries the Snapshot.
        self._records[_plan_id(record.plan)] = record
        view = self._plan_view(sq, record, store=False)
        result = self._review_doc(sq, record, view, cap, vice, chips)
        self._cached_review = result
        self._save_state()
        return deepcopy(result)

    def _review_doc(
        self,
        sq: Squad,
        record: _Record,
        view: dict[str, Any],
        captain: int | None,
        vice_captain: int | None,
        chips: ChipReport,
    ) -> dict[str, Any]:
        snap, plan = record.snap, record.plan
        club_ids = [sq.players[i]["team"] for i in [*record.signature]]
        candidates = swap_candidates(sq)
        roles = {i: "xi" for i in plan.starting_xi} | {i: "bench" for i in plan.bench}
        for candidate in candidates:
            candidate["squad_role"] = roles.get(candidate["id"], "outside")
        return {
            "gameweek": snap.gameweek,
            "deadline": snap.rules.next_deadline.isoformat() if snap.rules.next_deadline else None,
            "prices_as_of": snap.responses["/bootstrap-static/"].fetched_at.isoformat(),
            "gameweek_in_play": gameweek_window(snap.bootstrap, now=self._now()).in_play,
            "approval": _approval(snap),
            "current_team": current_team_view(sq, record.team, captain, vice_captain),
            "fixture_grid": fixture_grid(sq, club_ids),
            "plan": view,
            "chips": asdict(chips),
            "swap_candidates": candidates,
            **{name: derive(sq) for name, derive in DERIVED_VIEW_FIELDS.items()},
            "dry_run": self._dry_run,
            "transfers_write_verified": self._transfers_write_verified,
        }

    def _cached_expired(self) -> bool:
        assert self._cached_review is not None
        rec = self._records.get(self._cached_review["plan"]["id"])
        return rec is not None and gameweek_window(rec.snap.bootstrap, now=self._now()).opening

    def revalidate(self) -> dict[str, Any]:
        """For a Plan opened without a Run, check it against the latest FPL data without
        replacing owner edits. A Run's Plan is not checked on a revisit."""
        current_run_id = self._latest_run_id()
        if self._cached_review is not None and current_run_id != self._state_run_id:
            self.invalidate()
        if self._cached_review is None:
            self.review()
        if self._run_data() is not None:
            return {"stale": False, "reasons": []}
        assert self._cached_review is not None
        plan_id = self._cached_review["plan"]["id"]
        rec = self._record(plan_id)
        latest = self._latest()
        reasons = self._check_reasons(rec, latest, self._team_data()[0])
        if latest != rec.snap:
            reasons.insert(0, "The Snapshot has changed since this Plan was prepared.")
        return {"stale": bool(reasons), "reasons": reasons}

    def invalidate(self) -> None:
        """Discard the active review when a new Run supersedes its Plan."""
        with self._state_lock:
            self._records.clear()
            self._cached_review = None
            self._state_run_id = self._latest_run_id()
            self._state_path.unlink(missing_ok=True)

    # ---- check, edit, approve -------------------------------------------------------------

    def refresh(self, plan_id: str, current: CurrentFpl) -> dict[str, Any]:
        """Recheck the Plan on FPL data just read, without reading it again.

        The review then shows the new data. A Plan the differences leave standing is kept, with
        its edits; otherwise the rechecked Plan is offered as a diff.
        """
        run = self._run_data()
        # Captains and used Chips come from the Run's read; the squad is the one just read.
        if run is None or run.account is None:
            _, cap, vice, used_chips = self._team_data()
        else:
            cap, vice = run.account.captain, run.account.vice_captain
            used_chips = run.account.used_chips
        with self._state_lock:
            # Last season's history does not change, so the Run's copy still applies.
            latest = current.snapshot.with_priors(self._record(plan_id).snap.priors)
            team = current.team or self._record(plan_id).team
            return self._recheck(plan_id, latest, (team, cap, vice, used_chips))

    def save_repriced_plan(self, plan_id: str, plan: Plan, snapshot: Snapshot, team: Team) -> None:
        """Keep the proposed squad and its edits when live prices prevent Apply."""
        with self._state_lock:
            rec = self._record(plan_id)
            latest = snapshot.with_priors(rec.snap.priors)
            run = self._run_data()
            if run is not None and run.account is not None:
                cap, vice, used_chips = (
                    run.account.captain,
                    run.account.vice_captain,
                    run.account.used_chips,
                )
            else:
                _, cap, vice, used_chips = self._team_data()
            squad = Squad(latest, self._project(latest, rec.rules.horizon, rec.rules.risk_aversion))
            chips = self._chip_advice(latest, team, used_chips, squad.proj)
            updated = replace(
                rec,
                plan=plan,
                snap=latest,
                team=team,
                signature=self._signature(latest, plan, team),
                chip_warnings=chips.warnings,
            )
            same_squad = {p.player_id for p in team.players} == {
                p.player_id for p in rec.team.players
            }

            def reprice_edit(edit: Plan | None, chip: str | None) -> Plan | None:
                if edit is None:
                    return None
                if same_squad:
                    return reprice_plan(edit, latest, team)
                # Some trades have already been made on FPL. Derive these edits' transfers
                # from the new starting squad, just as for a new manual transfer edit.
                return self._rebuild_transfers(
                    replace(updated, chip=chip),
                    edit,
                    edit.starting_xi,
                    edit.bench,
                    {*edit.starting_xi, *edit.bench},
                )

            updated = replace(
                updated,
                original_plan=reprice_edit(rec.original_plan, rec.original_chip),
                undo_plan=reprice_edit(rec.undo_plan, rec.undo_chip),
            )
            view = self._plan_view(squad, updated, store=False)
            self._cached_review = self._review_doc(squad, updated, view, cap, vice, chips)
            self._records.pop(plan_id)
            self._records[view["id"]] = updated
            self._mark_schedule_plan_changed(latest.gameweek)
            self._save_state()

    def _recheck(
        self,
        plan_id: str,
        latest: Snapshot,
        account: tuple[Team, int | None, int | None, list[UsedChip] | None],
    ) -> dict[str, Any]:
        rec = self._record(plan_id)
        team, cap, vice, used_chips = account
        reasons = self._check_reasons(rec, latest, team)
        # An accepted player FPL's live data rules out is dropped, and the Plan rechecked
        dropped = _dropped_accepted(rec, latest, team)
        kept_rules = replace(rec.rules, accepted=rec.rules.accepted - dropped.keys())
        from opentelemetry import metrics

        metrics.get_meter("fpl_agent.review").create_counter("fpl_stale_plan_checks_total").add(
            1, {"result": "stale" if reasons else "current"}
        )
        if not reasons:
            seen = list(rec.changes)
            return {"valid": True, "reasons": seen} | ({"plan_changed": False} if seen else {})
        changes = tuple(dict.fromkeys((*rec.changes, *reasons)))
        old_squad = Squad(
            rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
        )
        old_view = self._plan_view(old_squad, rec, store=False)
        squad = Squad(latest, self._project(latest, rec.rules.horizon, rec.rules.risk_aversion))
        chips = self._chip_advice(latest, team, used_chips, squad.proj)
        advised = chips.recommended.name if chips.recommended else None
        chip = rec.chip if rec.edited else advised
        plan = self._proposal(squad, replace(rec, rules=kept_rules), team, chip)
        # The agent's own proposal, before and after, says whether the differences matter.
        stands = (
            chip == rec.chip
            and plan == self._proposal(old_squad, rec, rec.team, chip)
            and not (rec.edited and _buys_repriced(rec, latest))
            and not (rec.edited and dropped.keys() & {t.in_id for t in rec.plan.transfers})
        )
        if stands:
            replacement = replace(
                rec,
                rules=kept_rules,
                snap=latest,
                team=team,
                signature=self._signature(latest, rec.plan, team),
                chip_warnings=chips.warnings,
                changes=changes,
            )
        else:
            replacement = _Record(
                plan,
                kept_rules,
                latest,
                team,
                rec.captain_override,
                self._signature(latest, plan, team),
                chip,
                chips.warnings,
                rec.vice_override,
                lock_sources=rec.lock_sources,
                ban_sources=rec.ban_sources,
                bench_boost_scored=chip == "bboost",
                original_chip=chip,
                changes=changes,
            )
            self._approved = {entry for entry in self._approved if entry[0] != plan_id}
            self._mark_schedule_plan_changed(latest.gameweek)
        view = self._plan_view(squad, replacement)
        self._cached_review = self._review_doc(squad, replacement, view, cap, vice, chips)
        self._save_state()
        return {
            "valid": stands,
            "reasons": list(changes),
            "plan_changed": not stands,
            "replacement": view,
            "diff": {"before": old_view, "after": view},
        }

    def _proposal(self, squad: Squad, rec: _Record, team: Team, chip: str | None) -> Plan:
        """The Plan these data give under the record's rules and captain choices."""
        plan = make_plan(squad.snap, team, rec.rules, projections=squad.proj, chip=chip)
        if rec.captain_override is not None:
            plan = self._with_captain(squad, plan, rec.captain_override, strict=False, chip=chip)
        if rec.vice_override is not None:
            plan = self._with_vice(plan, rec.vice_override, strict=False)
        return plan

    @staticmethod
    def _chip_advice(
        snap: Snapshot, team: Team, used: list[UsedChip] | None, proj: dict[int, Projection]
    ) -> ChipReport:
        try:
            return advise(snap, team, used, proj=proj)
        except Exception as exc:
            return ChipReport(
                (),
                (),
                None,
                (f"Chip advice is unavailable due to an internal error ({type(exc).__name__}).",),
            )

    def _mark_schedule_plan_changed(self, gameweek: int) -> None:
        """Make an old approval stop satisfying the scheduler after a stale Plan is replaced."""
        with self._state_lock:
            self._write_schedule_plan_changed(gameweek)

    def _write_schedule_plan_changed(self, gameweek: int) -> None:
        path = self._dir / "schedule.json"
        try:
            state = json.loads(path.read_text())
        except FileNotFoundError:
            state = {}
        gw = state.setdefault(str(gameweek), {})
        gw["plan_changed"] = True
        gw["recheck_completed_at"] = self._now().isoformat()
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(state, temporary, sort_keys=True)
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def _check_reasons(
        self,
        rec: _Record,
        latest: Snapshot,
        current_team: Team | None = None,
        *,
        every_change: bool = True,
        settled: frozenset[int] = frozenset(),
        repriced: frozenset[int] = frozenset(),
    ) -> list[str]:
        """How FPL's data differs from the record's. `every_change=False`, once Apply has begun,
        keeps only what threatens the rest of it; `settled` players are already traded."""
        reasons: list[str] = []
        if latest.gameweek != rec.snap.gameweek:
            reasons.append(
                f"the Plan is for Gameweek {rec.snap.gameweek} but FPL is now on {latest.gameweek}"
            )
        if gameweek_window(rec.snap.bootstrap, now=self._now()).opening:
            reasons.append(
                f"Gameweek {rec.snap.gameweek} is locked now, so this Plan can no longer be applied"
            )
        reasons.extend(_finished_since(rec.snap, latest))
        if current_team is not None and not same_team(rec.team, current_team):
            reasons.append("the current FPL squad, bank, or free transfers changed")
        players = {p["id"]: p for p in latest.bootstrap["elements"]}
        bought = {t.in_id for t in rec.plan.transfers}
        dropped = _dropped_accepted(
            rec,
            latest,
            current_team or rec.team,
            affordability=every_change,
            skip=settled,
            budget_checked=repriced,
        )
        reasons.extend(
            _dropped_notice(players[pid]["web_name"], why)
            for pid, why in dropped.items()
            if every_change or pid in bought
        )
        for pid, (status, cost, chance) in rec.signature.items():
            if pid in settled:
                continue
            p = players[pid]
            now_status, now_cost, now_chance = _facts(p)
            price = now_cost != cost if every_change else pid in bought and now_cost > cost
            if price and pid not in repriced:
                reasons.append(
                    f"{p['web_name']} price changed from {cost / 10:.1f}m to {now_cost / 10:.1f}m"
                )
            available = (
                (now_status, now_chance) != (status, chance)
                if every_change
                else now_status != status and now_status != "a"
            )
            if available:
                reasons.append(f"{p['web_name']}'s availability changed in FPL's data")
        return reasons

    def edit(
        self,
        plan_id: str,
        *,
        swap: tuple[int, int] | None,
        captain: int | None,
        vice_captain: int | None,
    ) -> dict[str, Any]:
        rec = self._record(plan_id)
        rules, plan, override, vice_override = (
            rec.rules,
            rec.plan,
            rec.captain_override,
            rec.vice_override,
        )
        if swap is not None:
            out_id, in_id = swap
            squad = {*plan.starting_xi, *plan.bench}
            known = {p["id"] for p in rec.snap.bootstrap["elements"]}
            if out_id not in squad:
                raise EditError("the player to swap out is not in the proposed squad")
            if in_id in squad or in_id not in known:
                raise EditError("the player to swap in is already in the squad or unknown")
            rules = replace(
                rules, locks=rules.locks | {in_id}, bans=(rules.bans | {out_id}) - {in_id}
            )
            rules = replace(rules, locks=rules.locks - {out_id})
            try:
                plan = make_plan(
                    rec.snap,
                    rec.team,
                    rules,
                    projections=self._project(rec.snap, rules.horizon, rules.risk_aversion),
                    chip=rec.chip,
                )
            except LocksClashError as e:
                raise EditError("that swap clashes with: " + "; ".join(e.clashing)) from e
            except ValueError as e:
                raise EditError(str(e)) from e
        sq = Squad(rec.snap, self._project(rec.snap, rules.horizon, rules.risk_aversion))
        if captain is not None:
            override = captain
        if override is not None:
            plan = self._with_captain(sq, plan, override, strict=captain is not None, chip=rec.chip)
        if captain is not None and vice_override == captain:
            vice_override = None
        if vice_captain is not None:
            vice_override = vice_captain
        if vice_override is not None:
            plan = self._with_vice(plan, vice_override, strict=vice_captain is not None)
        new = _Record(
            plan,
            rules,
            rec.snap,
            rec.team,
            override,
            self._signature(rec.snap, plan, rec.team),
            rec.chip,
            rec.chip_warnings,
            vice_override,
            original_plan=rec.original_plan,
            undo_plan=rec.plan,
            edited=rec.edited,
            lock_sources=rec.lock_sources,
            ban_sources=rec.ban_sources,
            bench_boost_scored=rec.bench_boost_scored,
            undo_bench_boost_scored=rec.bench_boost_scored,
            original_chip=rec.original_chip,
            undo_chip=rec.chip,
            manual_edits=rec.manual_edits
            or swap is not None
            or captain is not None
            or vice_captain is not None,
            undo_manual_edits=rec.manual_edits,
            changes=rec.changes,
        )
        return self._plan_view(sq, new)

    def choose_chip(
        self, plan_id: str, chip: str | None, *, confirm_discard: bool = False
    ) -> dict[str, Any]:
        """Set or clear the owner's Chip choice and rebuild only what that choice requires."""
        with self._state_lock:
            rec = self._record(plan_id)
            if chip == rec.chip:
                raise EditError("that Chip is already selected")
            allowed_names = {"wildcard", "freehit", "bboost", "3xc"}
            if chip is not None:
                report = (self._cached_review or {}).get("chips", {})
                slot = next(
                    (
                        s
                        for s in report.get("slots", [])
                        if s.get("name") == chip and s.get("status") == "available"
                    ),
                    None,
                )
                if chip not in allowed_names or slot is None:
                    raise EditError("that Chip is unavailable for this Gameweek")
            replacing_squad = chip in {"wildcard", "freehit"}
            if rec.manual_edits and replacing_squad and not confirm_discard:
                raise EditError("confirm replacing your manual edits before choosing this Chip")

            projection = self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
            squad = Squad(rec.snap, projection)
            manual_edits = rec.manual_edits and not replacing_squad
            if (
                replacing_squad
                or (chip is None and rec.chip in {"wildcard", "freehit"})
                or not manual_edits
            ):
                plan = make_plan(rec.snap, rec.team, rec.rules, projections=projection, chip=chip)
            else:
                plan = rec.plan
                if rec.chip == "bboost":
                    bench_points = sum(projection[p].by_gameweek[plan.gameweek] for p in plan.bench)
                    plan = replace(
                        plan,
                        projected_points=plan.projected_points - bench_points,
                        net_gain=plan.net_gain - bench_points,
                    )
                if rec.chip == "3xc":
                    captain_points = projection[plan.captain].by_gameweek[plan.gameweek]
                    plan = replace(
                        plan,
                        projected_points=plan.projected_points - captain_points,
                        net_gain=plan.net_gain - captain_points,
                    )
                if chip == "bboost":
                    bench_points = sum(projection[p].by_gameweek[plan.gameweek] for p in plan.bench)
                    plan = replace(
                        plan,
                        projected_points=plan.projected_points + bench_points,
                        net_gain=plan.net_gain + bench_points,
                    )
                if chip == "3xc":
                    captain = max(
                        plan.starting_xi,
                        key=lambda pid: (projection[pid].by_gameweek[plan.gameweek], -pid),
                    )
                    plan = self._with_captain(squad, plan, captain, strict=True)
                    extra = projection[captain].by_gameweek[plan.gameweek]
                    plan = replace(
                        plan,
                        projected_points=plan.projected_points + extra,
                        net_gain=plan.net_gain + extra,
                    )
            original_plan = rec.original_plan or rec.plan
            original_chip = rec.original_chip if rec.original_plan is not None else rec.chip
            updated = replace(
                rec,
                plan=plan,
                chip=chip,
                signature=self._signature(rec.snap, plan, rec.team),
                original_plan=original_plan,
                original_chip=original_chip,
                undo_plan=rec.plan,
                undo_chip=rec.chip,
                edited=True,
                bench_boost_scored=chip == "bboost",
                undo_bench_boost_scored=rec.bench_boost_scored,
                manual_edits=manual_edits,
                undo_manual_edits=rec.manual_edits,
            )
            return self._plan_view(squad, updated)

    def manual_edit(self, plan_id: str, edit: dict[str, Any]) -> dict[str, Any]:
        """Apply one exact owner edit. This path never invokes the optimiser."""
        with self._state_lock:
            return self._manual_edit(plan_id, edit)

    def _manual_edit(self, plan_id: str, edit: dict[str, Any]) -> dict[str, Any]:
        rec = self._record(plan_id)
        original = rec.original_plan or rec.plan
        plan = rec.plan
        selected_chip = rec.chip
        if edit.get("reset"):
            if edit != {"reset": True}:
                raise EditError("reset must be the only edit")
            plan = original
            edited = False
            selected_chip = rec.original_chip
            manual_edits = False
            bench_boost_scored = selected_chip == "bboost"
        elif edit.get("undo"):
            if edit != {"undo": True}:
                raise EditError("undo must be the only edit")
            if rec.undo_plan is None:
                raise EditError("there is no edit to undo")
            plan = rec.undo_plan
            edited = plan != original
            bench_boost_scored = rec.undo_bench_boost_scored
            selected_chip = rec.undo_chip
            manual_edits = rec.undo_manual_edits
        else:
            kinds = [
                key
                for key in ("lineup", "bench", "transfer", "captain", "vice_captain")
                if key in edit
            ]
            if len(kinds) != 1 or len(edit) != 1:
                raise EditError("make exactly one edit at a time")
            kind = kinds[0]
            sq = Squad(
                rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
            )
            if kind == "lineup":
                move = edit[kind]
                out_id, in_id = move.get("out"), move.get("in")
                if out_id not in plan.starting_xi or in_id not in plan.bench:
                    raise EditError(
                        "lineup edit must swap one starting player with one bench player"
                    )
                xi_list = list(plan.starting_xi)
                bench_list = list(plan.bench)
                xi_list[xi_list.index(out_id)], bench_list[bench_list.index(in_id)] = in_id, out_id
                self._validate_lineup(rec.snap, rec.rules, xi_list)
                plan = replace(plan, starting_xi=tuple(xi_list), bench=tuple(bench_list))
                if plan.captain == out_id:
                    plan = replace(plan, captain=in_id)
                if plan.vice_captain == out_id:
                    plan = replace(
                        plan,
                        vice_captain=in_id
                        if in_id != plan.captain
                        else next(p for p in xi_list if p != plan.captain),
                    )
                plan = self._recompute_points(sq, rec.plan, plan, rec.chip, rec.bench_boost_scored)
            elif kind == "bench":
                bench = edit[kind]
                if not isinstance(bench, list) or set(bench) != set(plan.bench):
                    raise EditError(
                        "bench order must contain each proposed bench player exactly once"
                    )
                if not bench or sq.players[bench[0]]["element_type"] != 1:
                    raise EditError("the goalkeeper must stay in the first bench slot")
                plan = replace(plan, bench=tuple(bench))
            elif kind == "transfer":
                move = edit[kind]
                out_id, in_id = move.get("out"), move.get("in")
                squad = [*plan.starting_xi, *plan.bench]
                if out_id not in squad:
                    raise EditError("the player to replace is not in the proposed squad")
                if in_id in squad or in_id not in sq.players:
                    raise EditError(
                        "the replacement must be a known player outside the proposed squad"
                    )
                if sq.players[out_id]["element_type"] != sq.players[in_id]["element_type"]:
                    raise EditError("a transfer must replace a player in the same position")
                new_squad = set(squad) - {out_id} | {in_id}
                self._validate_squad(rec, new_squad)
                if out_id in plan.starting_xi:
                    xi = tuple(in_id if p == out_id else p for p in plan.starting_xi)
                else:
                    xi = plan.starting_xi
                bench = tuple(in_id if p == out_id else p for p in plan.bench)
                if sq.players[out_id]["element_type"] == 1 and out_id in plan.bench:
                    bench = tuple(
                        sorted(
                            bench,
                            key=lambda p: (
                                sq.players[p]["element_type"] != 1,
                                plan.bench.index(out_id)
                                if p == in_id
                                else plan.bench.index(p)
                                if p in plan.bench
                                else 0,
                            ),
                        )
                    )
                self._validate_lineup(rec.snap, rec.rules, xi)
                plan = self._rebuild_transfers(rec, plan, xi, bench, new_squad)
                if plan.captain == out_id:
                    plan = replace(plan, captain=in_id)
                if plan.vice_captain == out_id:
                    plan = replace(
                        plan,
                        vice_captain=in_id
                        if in_id != plan.captain
                        else next(p for p in xi if p != plan.captain),
                    )
                plan = self._recompute_points(sq, rec.plan, plan, rec.chip, rec.bench_boost_scored)
            elif kind in ("captain", "vice_captain"):
                plan = (
                    self._with_captain(sq, plan, edit[kind], strict=True)
                    if kind == "captain"
                    else self._with_vice(plan, edit[kind], strict=True)
                )
            edited = True
            manual_edits = True
            bench_boost_scored = rec.bench_boost_scored
            if (rec.chip or "").lower().replace("_", " ") in {"bench boost", "bboost"}:
                if not bench_boost_scored:
                    g0 = sq.gws[0]
                    gain = sum(sq.proj[pid].by_gameweek[g0] for pid in plan.bench)
                    plan = replace(
                        plan,
                        projected_points=plan.projected_points + gain,
                        net_gain=plan.net_gain + gain,
                    )
                bench_boost_scored = True
        new = replace(
            rec,
            plan=plan,
            signature=self._signature(rec.snap, plan, rec.team),
            original_plan=original,
            undo_plan=rec.plan,
            edited=edited,
            bench_boost_scored=bench_boost_scored,
            undo_bench_boost_scored=rec.bench_boost_scored,
            chip=selected_chip,
            undo_chip=rec.chip,
            manual_edits=manual_edits,
            undo_manual_edits=rec.manual_edits,
        )
        problems = _edited_plan_grounding(plan, rec.snap)
        if problems:
            raise EditError("the edited Plan failed grounding validation: " + "; ".join(problems))
        return self._plan_view(
            Squad(
                rec.snap,
                self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion),
            ),
            new,
        )

    @staticmethod
    def _validate_lineup(snap: Snapshot, rules: PlanRules, xi: list[int] | tuple[int, ...]) -> None:
        boot = snap.bootstrap
        if len(xi) != snap.rules.squad_play:
            raise EditError(f"the starting XI must contain {snap.rules.squad_play} players")
        players = {p["id"]: p for p in boot["elements"]}
        if sum(players[p]["element_type"] == 1 for p in xi) != 1:
            raise EditError("the starting XI must have exactly one goalkeeper")
        types = {t["id"]: t for t in boot["element_types"]}
        counts = {t: sum(players[p]["element_type"] == t for p in xi) for t in types}
        for t, info in types.items():
            low, high = info["squad_min_play"], info["squad_max_play"]
            if t in rules.formation:
                low, high = max(low, rules.formation[t][0]), min(high, rules.formation[t][1])
            if counts[t] < low or counts[t] > high:
                raise EditError(
                    f"starting XI position {t} must have between {low} and {high} players"
                )

    def _validate_squad(self, rec: _Record, squad: set[int]) -> None:
        snap = rec.snap
        players = {p["id"]: p for p in snap.bootstrap["elements"]}
        if len(squad) != snap.rules.squad_size:
            raise EditError(f"the squad must contain {snap.rules.squad_size} players")
        counts: dict[int, int] = {}
        clubs: dict[int, int] = {}
        for pid in squad:
            row = players[pid]
            counts[row["element_type"]] = counts.get(row["element_type"], 0) + 1
            clubs[row["team"]] = clubs.get(row["team"], 0) + 1
        for t, info in {x["id"]: x for x in snap.bootstrap["element_types"]}.items():
            if counts.get(t, 0) != info["squad_select"]:
                raise EditError("the squad position limits would be broken")
        if max(clubs.values(), default=0) > snap.rules.team_limit:
            raise EditError(f"no more than {snap.rules.team_limit} players may come from one club")

    def _constraint_sources(
        self, snap: Snapshot, rules: PlanRules
    ) -> tuple[dict[int, str], dict[int, str]]:
        """Resolve owner Locks/Bans to their stored Conviction bet or Swipe for warning text."""
        labels = {p["id"]: p["web_name"] for p in snap.bootstrap["elements"]}
        locks: dict[int, str] = {}
        bans: dict[int, str] = {}
        store = AgentStore(self._dir / "agent.db")
        for bet in store.load_preferences().conviction_bets:
            if bet.active(snap.gameweek) and bet.player_id in labels:
                label = f"Conviction bet {bet.kind.title()}: {labels[bet.player_id]}"
                (locks if bet.kind == "lock" else bans)[bet.player_id] = label
        run = store.latest_run()
        if run is not None and run.gameweek == snap.gameweek:
            for swipe in run.swipes:
                pid = int(swipe.get("player_id", -1))
                kind = swipe.get("kind")
                if pid not in labels:
                    continue
                if kind == "lock" and pid in rules.locks:
                    locks.setdefault(pid, f"Swipe Lock: {labels[pid]}")
                elif kind == "reject" and pid in rules.bans:
                    bans.setdefault(pid, f"Swipe Reject (Ban): {labels[pid]}")
        for pid in rules.locks:
            locks.setdefault(pid, f"Plan Lock: {labels.get(pid, pid)}")
        for pid in rules.bans:
            bans.setdefault(pid, f"Plan Ban: {labels.get(pid, pid)}")
        return locks, bans

    def _rebuild_transfers(
        self, rec: _Record, plan: Plan, xi: tuple[int, ...], bench: tuple[int, ...], squad: set[int]
    ) -> Plan:
        players = {p["id"]: p for p in rec.snap.bootstrap["elements"]}
        baseline = {p.player_id: p.selling_price for p in rec.team.players}
        outs = sorted(set(baseline) - squad)
        ins = sorted(squad - set(baseline))
        transfers = []
        for incoming in ins:
            matching = next(
                (
                    out
                    for out in outs
                    if players[out]["element_type"] == players[incoming]["element_type"]
                ),
                None,
            )
            if matching is None:
                raise EditError("transfers must preserve the squad's position limits")
            outs.remove(matching)
            player_in, player_out = players[incoming], players[matching]
            projections = self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
            points_diff = (
                projections[incoming].by_gameweek[rec.plan.gameweek]
                - projections[matching].by_gameweek[rec.plan.gameweek]
                if rec.chip == "freehit"
                else projections[incoming].total - projections[matching].total
            )
            transfers.append(
                Transfer(
                    matching,
                    player_out["web_name"],
                    baseline[matching],
                    incoming,
                    player_in["web_name"],
                    player_in["now_cost"],
                    points_diff,
                )
            )
        # An existing squad's budget comes from its bank and actual sales. Keeping an owned
        # player costs nothing, even if price rises have taken the squad over the starting budget.
        bank = rec.team.bank + sum(t.sell_price - t.buy_price for t in transfers)
        count = len(transfers)
        is_no_hit = (rec.chip or "").lower().replace("_", " ") in {
            "wildcard",
            "free hit",
            "freehit",
        }
        free_used = 0 if is_no_hit else min(count, rec.team.free_transfers)
        hits = 0 if is_no_hit else count - free_used
        hit_cost = hits * rec.rules.hit_cost
        max_free = 1 + rec.snap.rules.max_extra_free_transfers
        next_ft = min(
            rec.team.free_transfers + 1 if is_no_hit else rec.team.free_transfers - free_used + 1,
            max_free,
        )
        return replace(
            plan,
            starting_xi=xi,
            bench=bench,
            transfers=tuple(transfers),
            bank_after=bank,
            free_transfers_used=free_used,
            free_transfers_next=next_ft,
            hits=hits,
            hit_cost=hit_cost,
            banking="use" if free_used else "roll",
            net_gain=plan.projected_points - plan.keep_points - hit_cost,
            names={
                **plan.names,
                **{pid: player["web_name"] for pid, player in players.items() if pid in squad},
            },
        )

    @staticmethod
    def _recompute_points(
        sq: Squad, before: Plan, plan: Plan, chip: str | None, bench_boost_scored: bool
    ) -> Plan:
        g0 = sq.gws[0]
        projected = plan.projected_points
        # A manual lineup changes only the current Gameweek; later selections stay unchanged.
        for pid in before.starting_xi:
            projected -= sq.proj[pid].by_gameweek[g0]
        for pid in plan.starting_xi:
            projected += sq.proj[pid].by_gameweek[g0]
        captain_multiplier = 2 if chip == "3xc" else 1
        projected += captain_multiplier * (
            sq.proj[plan.captain].by_gameweek[g0] - sq.proj[before.captain].by_gameweek[g0]
        )
        projected += sum(t.points_diff for t in plan.transfers) - sum(
            t.points_diff for t in before.transfers
        )
        if (chip or "").lower().replace("_", " ") in {"bench boost", "bboost"}:
            if bench_boost_scored:
                for pid in before.bench:
                    projected -= sq.proj[pid].by_gameweek[g0]
                for pid in plan.bench:
                    projected += sq.proj[pid].by_gameweek[g0]
        return replace(
            plan, projected_points=projected, net_gain=projected - plan.keep_points - plan.hit_cost
        )

    def check_approval(self, plan_id: str, play_chip: bool) -> None:
        """Validate the saved Plan's Bank after and Chip confirmation without reading FPL."""
        rec = self._record(plan_id)
        check_bank_after(rec.plan)
        if play_chip and rec.chip is None:
            raise ChipError("no chip is recommended for this Plan, so there is none to play")
        if rec.chip is not None and not play_chip:
            raise ChipError(
                f"confirm playing {label(rec.chip)}, or decline it to recalculate the Plan "
                "without it before Approval"
            )

    def approve(
        self,
        plan_id: str,
        *,
        play_chip: bool = False,
        gate: Callable[[int], None] | None = None,
        current: CurrentFpl | None = None,
    ) -> dict[str, Any]:
        """Validate and record Approval of this exact Plan revision. Nothing is sent to FPL.

        A Plan with a Chip needs the Chip's own confirmation (`play_chip`). Declining the Chip
        is a Plan edit (`choose_chip(None)`) that recalculates a consistent no-Chip Plan first.
        `current` is FPL's data already read for this Approval (`read_current`); FPL is read
        outside the review lock either way. `gate(gameweek)` runs after validation and before
        anything is recorded; it raises to refuse the Approval.
        """
        self.check_approval(plan_id, play_chip)
        reasons = self.upstream_reasons(plan_id, include_team=True, current=current)
        with self._state_lock:
            rec = self._record(plan_id)
            if reasons:
                raise StalePlanError(reasons)
            if gate is not None:
                gate(rec.snap.gameweek)
            if rec.changes:  # approved, so seen
                rec = self._records[plan_id] = replace(rec, changes=())
                shown = (self._cached_review or {}).get("plan", {})
                if shown.get("id") == plan_id:
                    shown["changes"] = []
                self._save_state()
            sq = Squad(
                rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
            )
            view = self._plan_view(sq, rec, store=False)
            if (plan_id, view["chip"]) not in self._approved:
                self._append_approval(plan_id, rec, view)
                self._approved.add((plan_id, view["chip"]))
            return {
                "plan_id": plan_id,
                "gameweek": rec.snap.gameweek,
                "view": view,
                "plan": asdict(rec.plan),
                "team": {
                    "players": [asdict(p) for p in rec.team.players],
                    "bank": rec.team.bank,
                    "free_transfers": rec.team.free_transfers,
                },
                "checklist": build_checklist(view),
            }

    def live_team(self) -> Team:
        """The owner's squad as FPL has it now."""
        return self._fetch_team()

    def current_plan_id(self) -> str:
        """The Plan revision the review shows now."""
        return str(self.review()["plan"]["id"])

    def read_current(
        self,
        plan_id: str,
        *,
        include_team: bool = False,
        step: Callable[[str], None] = _no_step,
    ) -> CurrentFpl:
        """Read FPL's current data once for a check of this Plan, never from a cache. Takes
        no lock."""
        rec = self._record(plan_id)
        try:
            step(READING_FPL)
            latest = self._latest(live=True)
            team = None
            if include_team:
                step(CHECKING_TEAM)
                team = self._fetch_team()
        except GameweekNotOpenError as e:
            raise StalePlanError(
                [
                    f"{not_open_message(e.gameweek)}. Approve becomes possible as soon as FPL "
                    f"opens it, usually a few minutes after the Gameweek {rec.snap.gameweek} "
                    "Deadline."
                ]
            ) from e
        return CurrentFpl(latest, team)

    def upstream_reasons(
        self,
        plan_id: str,
        *,
        include_team: bool = False,
        current: CurrentFpl | None = None,
        every_change: bool = True,
        settled: frozenset[int] = frozenset(),
        repriced: frozenset[int] = frozenset(),
    ) -> list[str]:
        """Why FPL's current data no longer supports this Plan; empty when it still does.

        The squad check is left out after Approval: Apply itself changes the FPL squad.
        """
        rec = self._record(plan_id)
        current = current or self.read_current(plan_id, include_team=include_team)
        reasons = self._check_reasons(
            rec,
            current.snapshot,
            current.team,
            every_change=every_change,
            settled=settled,
            repriced=repriced,
        )
        blocked = _approval(current.snapshot)["reason"]
        if blocked:
            reasons.append(blocked)
        return reasons

    # ---- helpers --------------------------------------------------------------------------

    def _latest(self, *, live: bool = False) -> Snapshot:
        fetch = self._fetch_live if live else self._fetch_snapshot
        if fetch is not None:
            return fetch()
        raise NoSnapshotError("current FPL data is unavailable; refresh the app after reconnecting")

    def _team_data(self) -> tuple[Team, int | None, int | None, list[UsedChip] | None]:
        if self._fetch_account is not None:
            return self._fetch_account()
        team, captain, vice = load_team(self._dir / "team.json")
        return team, captain, vice, self._used_chips()

    def _record(self, plan_id: str) -> _Record:
        try:
            return self._records[plan_id]
        except KeyError:
            raise UnknownPlanError(plan_id) from None

    def _plan_view(self, sq: Squad, rec: _Record, *, store: bool = True) -> dict[str, Any]:
        plan_id = _plan_id(rec.plan)
        if store:
            self._records[plan_id] = rec
        prices = {o.player_id: o.selling_price for o in rec.team.players}
        extra = [*rec.chip_warnings, *(f"Fallback used: {f}" for f in self._fallbacks())]
        view = plan_view(sq, rec.plan, plan_id, old_prices=prices, extra_warnings=extra)
        view["chip"] = rec.chip
        view["changes"] = list(rec.changes)
        if rec.chip is not None:
            no_chip = make_plan(rec.snap, rec.team, rec.rules, projections=sq.proj, chip=None)
            without_chip_points = no_chip.projected_points
            without_chip_hit_cost = no_chip.hit_cost
            if rec.manual_edits and rec.chip == "bboost":
                without_chip_points = rec.plan.projected_points - sum(
                    sq.proj[pid].by_gameweek[rec.plan.gameweek] for pid in rec.plan.bench
                )
                without_chip_hit_cost = rec.plan.hit_cost
            elif rec.manual_edits and rec.chip == "3xc":
                without_chip_points = (
                    rec.plan.projected_points
                    - sq.proj[rec.plan.captain].by_gameweek[rec.plan.gameweek]
                )
                without_chip_hit_cost = rec.plan.hit_cost
            view["chip_comparison"] = {
                "projected_points_without_chip": round(without_chip_points, 2),
                "hit_cost_without_chip": without_chip_hit_cost,
                "projected_difference": round(
                    round(rec.plan.projected_points, 2) - round(without_chip_points, 2), 2
                ),
            }
        else:
            view["chip_comparison"] = None
        view["edited_by_owner"] = rec.edited
        view["has_manual_edits"] = rec.manual_edits
        view["explanation_scope"] = "describes_agent_plan" if rec.edited else "current_plan"
        grounding_problems = _edited_plan_grounding(rec.plan, rec.snap)
        view["grounding_valid"] = not grounding_problems
        view["lineup_limits"] = {
            "size": rec.snap.rules.squad_play,
            "positions": {
                str(t["id"]): {
                    "minimum": max(
                        t["squad_min_play"],
                        rec.rules.formation.get(t["id"], (0, t["squad_max_play"]))[0],
                    ),
                    "maximum": min(
                        t["squad_max_play"],
                        rec.rules.formation.get(
                            t["id"], (t["squad_min_play"], t["squad_max_play"])
                        )[1],
                    ),
                }
                for t in rec.snap.bootstrap["element_types"]
            },
        }
        for player in view["xi"]:
            player["squad_role"] = "xi"
        for player in view["bench"]:
            player["squad_role"] = "bench"
        if rec.edited and rec.original_plan is not None:
            before_squad = {*rec.original_plan.starting_xi, *rec.original_plan.bench}
            after_squad = {*rec.plan.starting_xi, *rec.plan.bench}
            for pid in sorted((before_squad - after_squad) & rec.rules.locks):
                source = (rec.lock_sources or {}).get(
                    pid, f"Lock for {sq.players[pid]['web_name']}"
                )
                view["warnings"].append(f"This edit overrides {source}.")
            for pid in sorted((after_squad - before_squad) & rec.rules.bans):
                source = (rec.ban_sources or {}).get(pid, f"Ban for {sq.players[pid]['web_name']}")
                view["warnings"].append(f"This edit overrides {source}.")
        if store:
            if self._cached_review is not None:
                self._cached_review["plan"] = view
            self._save_state()
        return view

    def _load_state(self) -> None:
        try:
            doc = json.loads(self._state_path.read_text())
            rec = _record_from_doc(doc["record"])
            self._records[_plan_id(rec.plan)] = rec
            self._cached_review = doc.get("review")
            self._state_run_id = doc.get("run_id")
            self._built_from = doc.get("built_from")
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            self._cached_review = None
            return
        self._backfill_derived_fields(rec)

    def _backfill_derived_fields(self, rec: _Record) -> None:
        """Add the view fields a state saved by an older version lacks, from the record's own
        Snapshot: no new Plan, no model call, the owner's edits and Approval untouched. Saved
        once, so later opens just read it. Register a new one in BACKFILLS."""
        review = self._cached_review
        if review is None:
            return
        pending = [step for step in BACKFILLS if step.needs(review)]
        if not pending:
            return
        try:
            sq = Squad(
                rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
            )
            filled = deepcopy(review)
            for step in pending:
                step.apply(filled, sq)
        except Exception:  # noqa: BLE001 - the saved review stays usable, just without the field
            return
        self._cached_review = filled
        self._save_state()

    def _save_state(self) -> None:
        with self._state_lock:
            if not self._records:
                return
            plan_id = (
                self._cached_review["plan"]["id"]
                if self._cached_review
                else next(reversed(self._records))
            )
            rec = self._records.get(plan_id) or next(reversed(self._records.values()))
            self._dir.mkdir(parents=True, exist_ok=True)
            self._state_run_id = self._latest_run_id()
            temporary_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self._dir,
                    prefix=f".{self._state_path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as temporary:
                    temporary_path = Path(temporary.name)
                    # One encode, then one write: json.dump writes the multi-megabyte
                    # Snapshot in many small chunks, several times slower (#182).
                    temporary.write(
                        json.dumps(
                            {
                                "record": _record_doc(rec),
                                "review": self._cached_review,
                                "run_id": self._state_run_id,
                                "built_from": self._built_from,
                            }
                        )
                    )
                os.replace(temporary_path, self._state_path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _signature(snap: Snapshot, plan: Plan, team: Team) -> Signature:
        by_id = {p["id"]: p for p in snap.bootstrap["elements"]}
        ids = {*plan.starting_xi, *plan.bench, *(o.player_id for o in team.players)}
        return {i: _facts(by_id[i]) for i in sorted(ids)}

    @staticmethod
    def _with_captain(
        sq: Squad, plan: Plan, captain: int, *, strict: bool, chip: str | None = None
    ) -> Plan:
        if captain not in plan.starting_xi:
            if strict:
                raise EditError("the captain must be in the starting XI")
            return plan
        g0 = sq.gws[0]
        multiplier = 2 if chip == "3xc" else 1
        gain = multiplier * (
            sq.proj[captain].by_gameweek[g0] - sq.proj[plan.captain].by_gameweek[g0]
        )
        vice = plan.vice_captain if plan.vice_captain != captain else plan.captain
        return replace(
            plan,
            captain=captain,
            vice_captain=vice,
            projected_points=plan.projected_points + gain,
            net_gain=plan.net_gain + gain,
        )

    @staticmethod
    def _with_vice(plan: Plan, vice: int, *, strict: bool) -> Plan:
        if vice not in plan.starting_xi or vice == plan.captain:
            if strict:
                raise EditError("the vice-captain must be a different player in the starting XI")
            return plan
        return replace(plan, vice_captain=vice)

    def _append_approval(self, plan_id: str, rec: _Record, view: dict[str, Any]) -> None:
        entry = {
            "plan_id": plan_id,
            "gameweek": rec.snap.gameweek,
            "approved_at": self._now().isoformat(),
            "transfers": [[t["out"]["id"], t["in"]["id"]] for t in view["transfers"]],
            "hit_cost": view["hit_cost"],
            "captain": view["captain"]["id"],
            "vice_captain": view["vice_captain"]["id"],
            "chip": view["chip"],
            "starting_xi": list(rec.plan.starting_xi),
            "bench": list(rec.plan.bench),
        }
        with (self._dir / "approvals.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")


def plan_id_from_doc(plan: dict[str, Any]) -> str:
    """Stable identifier used by the review and approval log for the complete Plan content."""
    key = json.dumps(plan, sort_keys=True)
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def _record_doc(rec: _Record) -> dict[str, Any]:
    return {
        "plan": asdict(rec.plan),
        "rules": {
            **asdict(rec.rules),
            "locks": sorted(rec.rules.locks),
            "bans": sorted(rec.rules.bans),
            "accepted": sorted(rec.rules.accepted),
            "start_preferences": sorted(rec.rules.start_preferences),
            "formation": {str(k): list(v) for k, v in rec.rules.formation.items()},
        },
        "snap": {
            "gameweek": rec.snap.gameweek,
            "taken_at": rec.snap.taken_at.isoformat(),
            "responses": {
                path: {"fetched_at": response.fetched_at.isoformat(), "body": response.body}
                for path, response in rec.snap.responses.items()
            },
            "priors": {str(pid): prior.to_doc() for pid, prior in rec.snap.priors.items()},
        },
        "team": {
            "players": [asdict(p) for p in rec.team.players],
            "bank": rec.team.bank,
            "free_transfers": rec.team.free_transfers,
        },
        "captain_override": rec.captain_override,
        "signature": {str(k): list(v) for k, v in rec.signature.items()},
        "chip": rec.chip,
        "chip_warnings": list(rec.chip_warnings),
        "vice_override": rec.vice_override,
        "original_plan": asdict(rec.original_plan) if rec.original_plan else None,
        "undo_plan": asdict(rec.undo_plan) if rec.undo_plan else None,
        "edited": rec.edited,
        "lock_sources": rec.lock_sources,
        "ban_sources": rec.ban_sources,
        "bench_boost_scored": rec.bench_boost_scored,
        "undo_bench_boost_scored": rec.undo_bench_boost_scored,
        "original_chip": rec.original_chip,
        "undo_chip": rec.undo_chip,
        "manual_edits": rec.manual_edits,
        "undo_manual_edits": rec.undo_manual_edits,
        "changes": list(rec.changes),
    }


def plan_from_doc(raw: dict[str, Any]) -> Plan:
    """Rebuild a Plan saved with `asdict`."""
    return Plan(
        **{
            **raw,
            "transfers": tuple(Transfer(**transfer) for transfer in raw["transfers"]),
            "starting_xi": tuple(raw["starting_xi"]),
            "bench": tuple(raw["bench"]),
            "warnings": tuple(raw["warnings"]),
            "names": {int(k): v for k, v in raw["names"].items()},
        }
    )


def _record_from_doc(doc: dict[str, Any]) -> _Record:
    def plan_from(raw: dict[str, Any] | None) -> Plan | None:
        return None if raw is None else plan_from_doc(raw)

    rules_raw = doc["rules"]
    rules = PlanRules(
        **{
            **rules_raw,
            "locks": frozenset(rules_raw["locks"]),
            "bans": frozenset(rules_raw["bans"]),
            "accepted": frozenset(rules_raw["accepted"]),
            "start_preferences": frozenset(rules_raw["start_preferences"]),
            "formation": {int(k): tuple(v) for k, v in rules_raw["formation"].items()},
        }
    )
    snap_raw = doc["snap"]
    snap = Snapshot(
        snap_raw["gameweek"],
        datetime.fromisoformat(snap_raw["taken_at"]),
        {
            path: FplResponse(path, datetime.fromisoformat(raw["fetched_at"]), raw["body"])
            for path, raw in snap_raw["responses"].items()
        },
        {int(pid): PlayerPrior.from_doc(d) for pid, d in snap_raw.get("priors", {}).items()},
    )
    team_raw = doc["team"]
    return _Record(
        plan=plan_from(doc["plan"]),  # type: ignore[arg-type]
        rules=rules,
        snap=snap,
        team=Team(
            tuple(OwnedPlayer(**p) for p in team_raw["players"]),
            team_raw["bank"],
            team_raw["free_transfers"],
        ),
        captain_override=doc["captain_override"],
        signature={
            # A record saved before the chance was kept compares as unchanged.
            int(k): (v[0], int(v[1]), v[2] if len(v) > 2 else None)
            for k, v in doc["signature"].items()
        },
        chip=doc["chip"],
        chip_warnings=tuple(doc["chip_warnings"]),
        vice_override=doc["vice_override"],
        original_plan=plan_from(doc["original_plan"]),
        undo_plan=plan_from(doc["undo_plan"]),
        edited=doc["edited"],
        lock_sources=doc["lock_sources"],
        ban_sources=doc["ban_sources"],
        bench_boost_scored=doc["bench_boost_scored"],
        undo_bench_boost_scored=doc["undo_bench_boost_scored"],
        original_chip=doc.get("original_chip"),
        undo_chip=doc.get("undo_chip"),
        manual_edits=doc.get("manual_edits", False),
        undo_manual_edits=doc.get("undo_manual_edits", False),
        changes=tuple(doc.get("changes", ())),
    )


def _plan_id(plan: Plan) -> str:
    return plan_id_from_doc(json.loads(json.dumps(asdict(plan))))


def _facts(player: dict[str, Any]) -> tuple[str, int, int | None]:
    """A player's availability and price. FPL leaves an available player's chance empty or 100."""
    status = player.get("status", "a")
    chance = player.get("chance_of_playing_next_round")
    return status, player["now_cost"], 100 if chance is None and status == "a" else chance


def _dropped_accepted(
    rec: _Record,
    latest: Snapshot,
    team: Team,
    *,
    affordability: bool = True,
    skip: frozenset[int] = frozenset(),
    budget_checked: frozenset[int] = frozenset(),
) -> dict[int, str]:
    """Accepted players FPL's live data now rules out, with the reason: unavailable (or doubtful
    under 75%), or costing more than the bank plus the best sale in his position (#196, A5)."""
    players = {p["id"]: p for p in latest.bootstrap["elements"]}
    selling = {o.player_id: o.selling_price for o in team.players}
    out: dict[int, str] = {}
    for pid in sorted(rec.rules.accepted):
        p = players.get(pid)
        if p is None or pid in selling or pid in skip:
            continue
        status, cost, chance = _facts(p)
        if not fit_to_play(status, chance):
            out[pid] = "he is injured, suspended or doubtful in FPL's data"
            continue
        if not affordability or pid in budget_checked:
            continue
        sellable = [
            price
            for o, price in selling.items()
            if o not in rec.rules.locks and players[o]["element_type"] == p["element_type"]
        ]
        if not sellable or cost > team.bank + max(sellable):
            out[pid] = f"he now costs {cost / 10:.1f}m, more than you can afford"
    return out


def _dropped_notice(name: str, why: str) -> str:
    return f"{name} was dropped from your accepted players: {why}"


def _buys_repriced(rec: _Record, latest: Snapshot) -> bool:
    costs = {p["id"]: p["now_cost"] for p in latest.bootstrap["elements"]}
    return any(costs[t.in_id] != t.buy_price for t in rec.plan.transfers)


def reprice_plan(plan: Plan, snapshot: Snapshot, team: Team) -> Plan:
    """Price the Plan's outstanding transfers against this FPL squad and its current Bank."""
    costs = {p["id"]: p["now_cost"] for p in snapshot.bootstrap["elements"]}
    selling = {p.player_id: p.selling_price for p in team.players}
    transfers = tuple(
        replace(t, sell_price=selling[t.out_id], buy_price=costs[t.in_id]) for t in plan.transfers
    )
    return replace(
        plan,
        transfers=transfers,
        bank_after=team.bank + sum(t.sell_price - t.buy_price for t in transfers),
    )


def check_bank_after(plan: Plan) -> None:
    if plan.bank_after < 0:
        amount = f"£{-plan.bank_after / 10:.1f}m"
        raise ApprovalBudgetError(
            f"{amount} over budget: replace players to free at least {amount}"
        )


def _approval(snap: Snapshot) -> dict[str, Any]:
    """Whether FPL accepts changes for the Plan's Gameweek now, from FPL's own `can_manage`
    flag on that event. During a live Gameweek FPL accepts changes for the next one."""
    event: dict[str, Any] = next(
        (e for e in snap.bootstrap["events"] if e["id"] == snap.gameweek), {}
    )
    if event.get("can_manage", True) is not False:
        return {"allowed": True, "reason": None}
    return {
        "allowed": False,
        "reason": f"FPL is not accepting changes for Gameweek {snap.gameweek} yet. Approve becomes "
        "possible when FPL opens it; the review checks again each time you open it.",
    }


def _finished_since(planned: Snapshot, latest: Snapshot) -> list[str]:
    """The Gameweek that was in play when the Plan was made has finished with final data."""
    in_play = gameweek_window(planned.bootstrap, now=planned.taken_at).in_play
    if in_play is None:
        return []
    event = next((e for e in latest.bootstrap["events"] if e["id"] == in_play), None)
    if event is None or not is_final(event):
        return []
    return [f"Gameweek {in_play} has finished; refresh the Plan on its final data"]


def same_team(left: Team, right: Team, *, repriced_sales: frozenset[int] = frozenset()) -> bool:
    def prices(team: Team) -> dict[int, int | None]:
        return {
            p.player_id: None if p.player_id in repriced_sales else p.selling_price
            for p in team.players
        }

    return (
        prices(left) == prices(right)
        and left.bank == right.bank
        and left.free_transfers == right.free_transfers
    )


def _edited_plan_grounding(plan: Plan, snap: Snapshot) -> list[str]:
    """Check every player named by an edited Plan against its source Snapshot."""
    players = {p["id"]: p for p in snap.bootstrap["elements"]}
    ids = {
        *plan.starting_xi,
        *plan.bench,
        *(t.out_id for t in plan.transfers),
        *(t.in_id for t in plan.transfers),
        plan.captain,
        plan.vice_captain,
    }
    claims = []
    problems = []
    for pid in sorted(ids):
        player = players.get(pid)
        if player is None:
            claims.append({"player_id": pid})
            continue
        if plan.names.get(pid) != player["web_name"]:
            problems.append(f"player {pid} name does not match the Snapshot")
        claims.append({"player_id": pid})
    return [*problems, *check_grounding(claims, snap)]
