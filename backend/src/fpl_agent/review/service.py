"""The review flow: build a Plan for the owner, check it is still valid, edit it, record Approval.

Approval only records the owner's decision here; nothing is written to FPL (that is the applier,
a later ticket). Plans are kept in memory for the life of the server, keyed by a content hash.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fpl_agent.applier import ApplyOutcome, PlanApplier
from fpl_agent.chips import ChipReport, UsedChip, advise, load_used_chips, may_auto_apply
from fpl_agent.plan import (
    LocksClashError,
    OwnedPlayer,
    Plan,
    PlanRules,
    Projection,
    Team,
    make_plan,
    project,
)
from fpl_agent.review.checklist import build_checklist
from fpl_agent.review.view import Squad, current_team_view, fixture_grid, plan_view, swap_candidates
from fpl_agent.snapshot import Snapshot, SnapshotStore


class NoSnapshotError(Exception):
    """No stored Snapshot, or no team file, to review."""


class UnknownPlanError(KeyError):
    pass


class EditError(ValueError):
    """The requested edit cannot hold; the message says why."""


class ChipError(ValueError):
    """The chip confirmation does not match what the Plan recommends."""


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
        used_chips: Callable[[], list[UsedChip]] | None = None,
        fetch_account: Callable[[], tuple[Team, int | None, int | None, list[UsedChip]]]
        | None = None,
        applier: PlanApplier | None = None,
        dry_run: bool = True,
        transfers_write_verified: bool = False,
        fallbacks: list[str] | Callable[[], list[str]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        fetch_snapshot: Callable[[], Snapshot] | None = None,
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
        self._records: dict[str, _Record] = {}
        self._approved: set[tuple[str, str | None]] = set()

    # ---- open -----------------------------------------------------------------------------

    def review(self) -> dict[str, Any]:
        snap = self._latest()
        team, cap, vice, used_chips = self._team_data()
        rules = self._rules()
        plan = make_plan(snap, team, rules)
        sq = Squad(snap, project(snap, rules.horizon, rules.risk_aversion))
        chips = self._chip_advice(snap, team, used_chips, sq.proj)
        record = _Record(
            plan,
            rules,
            snap,
            team,
            None,
            self._signature(snap, plan, team),
            chips.recommended.name if chips.recommended else None,
            chips.warnings,
        )
        view = self._plan_view(sq, record)
        club_ids = [sq.players[i]["team"] for i in [*record.signature]]
        return {
            "gameweek": snap.gameweek,
            "deadline": snap.rules.next_deadline.isoformat() if snap.rules.next_deadline else None,
            "current_team": current_team_view(sq, team, cap, vice),
            "fixture_grid": fixture_grid(sq, club_ids),
            "plan": view,
            "chips": asdict(chips),
            "swap_candidates": swap_candidates(sq),
            "dry_run": self._dry_run,
            "transfers_write_verified": self._transfers_write_verified,
        }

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
        if not reasons:
            return {"valid": True, "reasons": []}
        old_squad = Squad(rec.snap, project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion))
        old_view = self._plan_view(old_squad, rec, store=False)
        plan = make_plan(latest, team, rec.rules)
        squad = Squad(latest, project(latest, rec.rules.horizon, rec.rules.risk_aversion))
        if rec.captain_override is not None:
            plan = self._with_captain(squad, plan, rec.captain_override, strict=False)
        if rec.vice_override is not None:
            plan = self._with_vice(plan, rec.vice_override, strict=False)
        chips = self._chip_advice(latest, team, used_chips, squad.proj)
        replacement = _Record(
            plan,
            rec.rules,
            latest,
            team,
            rec.captain_override,
            self._signature(latest, plan, team),
            chips.recommended.name if chips.recommended else None,
            chips.warnings,
            rec.vice_override,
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
        snap: Snapshot, team: Team, used: list[UsedChip], proj: dict[int, Projection]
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
        path = self._dir / "schedule.json"
        try:
            state = json.loads(path.read_text())
        except FileNotFoundError:
            state = {}
        gw = state.setdefault(str(gameweek), {})
        gw["plan_changed"] = True
        gw["recheck_completed_at"] = self._now().isoformat()
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, sort_keys=True))
        temporary.replace(path)

    def _check_reasons(
        self, rec: _Record, latest: Snapshot, current_team: Team | None = None
    ) -> list[str]:
        reasons: list[str] = []
        if latest.gameweek != rec.snap.gameweek:
            reasons.append(
                f"the Plan is for Gameweek {rec.snap.gameweek} but FPL is now on {latest.gameweek}"
            )
        deadline = latest.rules.next_deadline
        if deadline is not None and deadline <= self._now():
            reasons.append("the Deadline has passed")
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
                plan = make_plan(rec.snap, rec.team, rules)
            except LocksClashError as e:
                raise EditError("that swap clashes with: " + "; ".join(e.clashing)) from e
            except ValueError as e:
                raise EditError(str(e)) from e
        sq = Squad(rec.snap, project(rec.snap, rules.horizon, rules.risk_aversion))
        if captain is not None:
            override = captain
        if override is not None:
            plan = self._with_captain(sq, plan, override, strict=captain is not None)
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
        )
        return self._plan_view(sq, new)

    def approve(self, plan_id: str, *, play_chip: bool = False) -> dict[str, Any]:
        """Record the Approval. A chip is played only with its own confirmation (`play_chip`)."""
        rec = self._record(plan_id)
        if play_chip and rec.chip is None:
            raise ChipError("no chip is recommended for this Plan, so there is none to play")
        reasons = self.check(plan_id)
        if reasons:
            raise StalePlanError(reasons)
        sq = Squad(rec.snap, project(rec.snap, rec.rules.horizon, rec.rules.risk_aversion))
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
        return stored_snap

    def _team_data(self) -> tuple[Team, int | None, int | None, list[UsedChip]]:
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
        return view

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
    def _with_captain(sq: Squad, plan: Plan, captain: int, *, strict: bool) -> Plan:
        if captain not in plan.starting_xi:
            if strict:
                raise EditError("the captain must be in the starting XI")
            return plan
        g0 = sq.gws[0]
        gain = sq.proj[captain].by_gameweek[g0] - sq.proj[plan.captain].by_gameweek[g0]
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


def _plan_id(plan: Plan) -> str:
    return plan_id_from_doc(json.loads(json.dumps(asdict(plan))))


def _same_team(left: Team, right: Team) -> bool:
    return (
        {(player.player_id, player.selling_price) for player in left.players}
        == {(player.player_id, player.selling_price) for player in right.players}
        and left.bank == right.bank
        and left.free_transfers == right.free_transfers
    )
