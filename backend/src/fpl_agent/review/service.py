"""The review flow: build a Plan for the owner, check it is still valid, edit it, record Approval.

Approval only records the owner's decision here; nothing is written to FPL (that is the applier,
a later ticket). Plans are kept in memory for the life of the server, keyed by a content hash.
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
from typing import Any

from fpl_agent.applier import ApplyOutcome, PlanApplier
from fpl_agent.chips import ChipReport, UsedChip, advise, load_used_chips, may_auto_apply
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
from fpl_agent.review.checklist import build_checklist
from fpl_agent.review.view import Squad, current_team_view, fixture_grid, plan_view, swap_candidates
from fpl_agent.rules import gameweek_window, is_final
from fpl_agent.snapshot import GameweekNotOpenError, Snapshot, SnapshotStore, not_open_message
from fpl_agent.workflow.store import AgentStore


class NoSnapshotError(Exception):
    """No stored Snapshot, or no team file, to review."""


class UnknownPlanError(KeyError):
    pass


class EditError(ValueError):
    """The requested edit cannot hold; the message says why."""


class ChipError(ValueError):
    """The chip confirmation does not match what the Plan recommends."""


class SnapshotExpiredError(Exception):
    """The stored Snapshot is from before a Deadline that has passed; a fresh one is needed.

    Not a failure: the owner's team is locked for `in_play`, and a Run fetches the Snapshot for
    `target`, the Gameweek FPL opens next."""

    def __init__(self, in_play: int | None, target: int | None) -> None:
        self.in_play, self.target = in_play, target
        locked = f"Gameweek {in_play}" if in_play else "The Gameweek"
        nxt = f"Gameweek {target}" if target else "the next Gameweek"
        self.locked = f"{locked} is in play and locked"
        self.message = f"{self.locked}. Getting FPL data for {nxt}."
        super().__init__(self.message)


class StalePlanError(Exception):
    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


@dataclass(frozen=True)
class _Record:
    plan: Plan
    rules: PlanRules
    snap: Snapshot
    team: Team
    captain_override: int | None
    signature: dict[int, tuple[str, int]]  # id -> (status, cost)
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
        applier: PlanApplier | None = None,
        dry_run: bool = True,
        transfers_write_verified: bool = False,
        fallbacks: list[str] | Callable[[], list[str]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        fetch_snapshot: Callable[[], Snapshot] | None = None,
        latest_run_id: Callable[[], str | None] = lambda: None,
    ) -> None:
        self._dir = Path(data_dir)
        self._rules = rules
        # The seam for sign-in (#12): the signed-in my-team endpoint can supply used chips.
        self._used_chips = used_chips or (lambda: load_used_chips(self._dir / "team.json"))
        self._fetch_account = fetch_account
        self._applier = applier
        self._dry_run = dry_run
        self._transfers_write_verified = transfers_write_verified
        static = [] if callable(fallbacks) else list(fallbacks or [])
        self._fallbacks = fallbacks if callable(fallbacks) else lambda: static
        self._now = now
        self._fetch_snapshot = fetch_snapshot
        self._latest_run_id = latest_run_id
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

    def _review(self) -> dict[str, Any]:
        current_run_id = self._latest_run_id()
        if self._cached_review is not None and current_run_id != self._state_run_id:
            self.invalidate()
        if self._cached_review is not None and self._cached_expired():
            # The Plan's Gameweek is locked now; it is replaced by one for the next Gameweek.
            self.invalidate()
        self._state_run_id = current_run_id
        if self._cached_review is not None:
            cached = deepcopy(self._cached_review)
            cached["dry_run"] = self._dry_run
            cached["transfers_write_verified"] = self._transfers_write_verified
            return cached
        snap = self._latest()
        team, cap, vice, used_chips = self._team_data()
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
        view = self._plan_view(sq, record)
        club_ids = [sq.players[i]["team"] for i in [*record.signature]]
        candidates = swap_candidates(sq)
        roles = {i: "xi" for i in plan.starting_xi} | {i: "bench" for i in plan.bench}
        for candidate in candidates:
            candidate["squad_role"] = roles.get(candidate["id"], "outside")
        result = {
            "gameweek": snap.gameweek,
            "deadline": snap.rules.next_deadline.isoformat() if snap.rules.next_deadline else None,
            "gameweek_in_play": gameweek_window(snap.bootstrap, now=self._now()).in_play,
            "approval": _approval(snap),
            "current_team": current_team_view(sq, team, cap, vice),
            "fixture_grid": fixture_grid(sq, club_ids),
            "plan": view,
            "chips": asdict(chips),
            "swap_candidates": candidates,
            "dry_run": self._dry_run,
            "transfers_write_verified": self._transfers_write_verified,
        }
        self._cached_review = result
        self._save_state()
        return deepcopy(result)

    def _cached_expired(self) -> bool:
        assert self._cached_review is not None
        rec = self._records.get(self._cached_review["plan"]["id"])
        return rec is not None and gameweek_window(rec.snap.bootstrap, now=self._now()).opening

    def revalidate(self) -> dict[str, Any]:
        """Check the persisted Plan against the latest Snapshot without replacing owner edits."""
        current_run_id = self._latest_run_id()
        if self._cached_review is not None and current_run_id != self._state_run_id:
            self.invalidate()
        if self._cached_review is None:
            self.review()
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

    def check(self, plan_id: str) -> list[str]:
        """Reasons the Plan no longer fits the latest FPL data; empty when it is still valid."""
        rec = self._record(plan_id)
        latest = self._latest()
        current_team, _, _, _ = self._team_data()
        return self._check_reasons(rec, latest, current_team)

    def check_and_refresh(self, plan_id: str) -> dict[str, Any]:
        """Re-check against fresh data and prepare a replacement Plan when the old one is stale."""
        rec = self._record(plan_id)
        latest = self._latest()
        team, cap, vice, used_chips = self._team_data()
        reasons = self._check_reasons(rec, latest, team)
        from opentelemetry import metrics

        metrics.get_meter("fpl_agent.review").create_counter("fpl_stale_plan_checks_total").add(
            1, {"result": "stale" if reasons else "current"}
        )
        if not reasons:
            return {"valid": True, "reasons": []}
        old_squad = Squad(
            rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion)
        )
        old_view = self._plan_view(old_squad, rec, store=False)
        squad = Squad(latest, self._project(latest, rec.rules.horizon, rec.rules.risk_aversion))
        chips = self._chip_advice(latest, team, used_chips, squad.proj)
        chip = chips.recommended.name if chips.recommended else None
        plan = make_plan(latest, team, rec.rules, projections=squad.proj, chip=chip)
        if rec.captain_override is not None:
            plan = self._with_captain(squad, plan, rec.captain_override, strict=False, chip=chip)
        if rec.vice_override is not None:
            plan = self._with_vice(plan, rec.vice_override, strict=False)
        replacement = _Record(
            plan,
            rec.rules,
            latest,
            team,
            rec.captain_override,
            self._signature(latest, plan, team),
            chip,
            chips.warnings,
            rec.vice_override,
            bench_boost_scored=chip == "bboost",
        )
        new_view = self._plan_view(squad, replacement)
        changed = plan != rec.plan
        if changed:
            self._approved = {entry for entry in self._approved if entry[0] != plan_id}
            self._mark_schedule_plan_changed(latest.gameweek)
        else:
            # Refresh the record's Snapshot and signature while keeping the same Plan and Approval.
            self._records[plan_id] = replacement
            return {"valid": True, "reasons": [], "plan_changed": False}
        return {
            "valid": False,
            "reasons": reasons,
            "plan_changed": changed,
            "replacement": new_view,
            "diff": {"before": old_view, "after": new_view},
        }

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
        self, rec: _Record, latest: Snapshot, current_team: Team | None = None
    ) -> list[str]:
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
        if current_team is not None and not _same_team(rec.team, current_team):
            reasons.append("the current FPL squad, bank, or free transfers changed")
        names = {p["id"]: p for p in latest.bootstrap["elements"]}
        bought = {t.in_id for t in rec.plan.transfers}
        for pid, (status, cost) in rec.signature.items():
            p = names[pid]
            if pid in bought and p["now_cost"] > cost:
                reasons.append(
                    f"{p['web_name']} price changed from {cost / 10:.1f}m to "
                    f"{p['now_cost'] / 10:.1f}m"
                )
            current_status = p.get("status", "a")
            if current_status != status and current_status != "a":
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
        bank = rec.team.bank + sum(t.sell_price - t.buy_price for t in transfers)
        spent = sum(players[pid]["now_cost"] for pid in squad)
        if spent > rec.snap.rules.total_spend:
            excess = spent - rec.snap.rules.total_spend
            raise EditError(f"the squad exceeds the Snapshot budget by £{excess / 10:.1f}m")
        if bank < 0:
            raise EditError(
                f"the transfer is unaffordable; it exceeds your bank by £{abs(bank) / 10:.1f}m"
            )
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

    def approve(self, plan_id: str, *, play_chip: bool = False) -> dict[str, Any]:
        """Record the Approval. A chip is played only with its own confirmation (`play_chip`)."""
        rec = self._record(plan_id)
        if play_chip and rec.chip is None:
            raise ChipError("no chip is recommended for this Plan, so there is none to play")
        try:
            latest = self._latest()
            reasons = self._check_reasons(rec, latest, self._team_data()[0])
        except GameweekNotOpenError as e:
            raise StalePlanError(
                [
                    f"{not_open_message(e.gameweek)}. Approve becomes possible as soon as FPL "
                    f"opens it, usually a few minutes after the Gameweek {rec.snap.gameweek} "
                    "Deadline."
                ]
            ) from e
        except SnapshotExpiredError as e:
            reason = f"{e.locked}. Run the recommendation to plan the next one."
            raise StalePlanError([reason]) from e
        blocked = _approval(latest)["reason"]
        if blocked:
            reasons.append(blocked)
        if reasons:
            raise StalePlanError(reasons)
        sq = Squad(rec.snap, self._project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion))
        view = self._plan_view(sq, rec, store=False)
        view["chip"] = rec.chip if play_chip else None
        if (plan_id, view["chip"]) not in self._approved:
            self._append_approval(plan_id, rec, view)
            self._approved.add((plan_id, view["chip"]))
        result = None
        if self._applier is not None:
            result = self._applier.apply(rec.plan, team=rec.team, chip=view["chip"])
            if result.record_event:
                self._append_apply_event(plan_id, rec, result)
        checklist = build_checklist(view)
        if result is not None:
            checklist["apply"] = {"success": result.success, "message": result.message}
        self.invalidate()
        return {
            "approved": True,
            "plan_id": plan_id,
            "gameweek": rec.snap.gameweek,
            "checklist": checklist,
            "apply": (
                None if result is None else {"success": result.success, "message": result.message}
            ),
        }

    def auto_apply_unapproved(self, gameweek: int) -> ApplyOutcome:
        """Rebuild and apply only a fresh no-Hit, no-Chip Plan under the owner's setting."""
        if self._applier is None:
            return ApplyOutcome(False, "The FPL applier is unavailable.")
        review = self.review()
        if review["gameweek"] != gameweek:
            return ApplyOutcome(False, "The current Plan is for a different Gameweek.")
        plan_id = review["plan"]["id"]
        record = self._record(plan_id)
        if not may_auto_apply(chip=record.chip, hit_cost=record.plan.hit_cost):
            return ApplyOutcome(False, "Auto-apply is limited to Plans with no Hit and no Chip.")
        current_team, _, _, _ = self._team_data()
        reasons = self._check_reasons(record, self._latest(), current_team)
        if reasons:
            return ApplyOutcome(False, "Plan needs a fresh review: " + "; ".join(reasons))
        result = self._applier.apply(record.plan, team=record.team, chip=None)
        if result.record_event:
            self._append_apply_event(plan_id, record, result)
        return result

    # ---- helpers --------------------------------------------------------------------------

    def _latest(self) -> Snapshot:
        if self._fetch_snapshot is not None:
            snap = self._fetch_snapshot()
            SnapshotStore(self._dir).save(snap)
            return snap
        stored_snap = SnapshotStore(self._dir).latest()
        if stored_snap is None:
            raise NoSnapshotError("no stored Snapshot; run `fpl-agent snapshot` first")
        window = gameweek_window(stored_snap.bootstrap, now=self._now())
        if window.opening:
            raise SnapshotExpiredError(window.in_play, window.target)
        return stored_snap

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
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            self._cached_review = None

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
                    json.dump(
                        {
                            "record": _record_doc(rec),
                            "review": self._cached_review,
                            "run_id": self._state_run_id,
                        },
                        temporary,
                    )
                os.replace(temporary_path, self._state_path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _signature(snap: Snapshot, plan: Plan, team: Team) -> dict[int, tuple[str, int]]:
        by_id = {p["id"]: p for p in snap.bootstrap["elements"]}
        ids = {*plan.starting_xi, *plan.bench, *(o.player_id for o in team.players)}
        return {
            i: (
                by_id[i].get("status", "a"),
                by_id[i]["now_cost"],
            )
            for i in sorted(ids)
        }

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
        }
        with (self._dir / "approvals.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def _append_apply_event(self, plan_id: str, rec: _Record, result: ApplyOutcome) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "plan_id": plan_id,
            "gameweek": rec.snap.gameweek,
            "applied_at": self._now().isoformat(),
            "success": result.success,
            "message": result.message,
        }
        with (self._dir / "apply-events.jsonl").open("a") as f:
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
    }


def _record_from_doc(doc: dict[str, Any]) -> _Record:
    def plan_from(raw: dict[str, Any] | None) -> Plan | None:
        if raw is None:
            return None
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
        signature={int(k): (v[0], int(v[1])) for k, v in doc["signature"].items()},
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
    )


def _plan_id(plan: Plan) -> str:
    return plan_id_from_doc(json.loads(json.dumps(asdict(plan))))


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


def _same_team(left: Team, right: Team) -> bool:
    return (
        {(player.player_id, player.selling_price) for player in left.players}
        == {(player.player_id, player.selling_price) for player in right.players}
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
