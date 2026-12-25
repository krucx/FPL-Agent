"""Approval and Apply for the current Run's Plan.

Approval records the exact Plan revision and Chip choice; it never writes to FPL. Apply is a
separate, explicit confirmation. Before any write is sent, the attempt is recorded in the Run's
durable checkpoint (`before_write`). From then on only a read-back of the FPL team can resolve
it: a match completes Apply without another write, a mismatch lists the exact remaining
differences and needs another confirmation, and an unavailable read-back leaves Apply
unverified so nothing can be retried blindly. The manual checklist is completed the same way:
by a read-back that matches the approved Plan.

Confirm Approval and the Apply confirmation each read FPL live once. Apply checks that the
approved changes still fit the live Bank before recording a write attempt. Opening either
stage shows what is stored and reads nothing.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from fpl_agent.actions import ActionTracker
from fpl_agent.applier import (
    ApplyError,
    ApplyOutcome,
    PlanApplier,
    SignedInTeam,
    remaining_transfers,
    team_differences,
)
from fpl_agent.chips import label
from fpl_agent.fpl_client import FplApiError, FplRateLimited
from fpl_agent.plan import OwnedPlayer, Plan, Team
from fpl_agent.review.service import (
    ApprovalBudgetError,
    ChipError,
    CurrentFpl,
    ReviewService,
    StalePlanError,
    UnknownPlanError,
    check_bank_after,
    plan_from_doc,
    reprice_plan,
    same_team,
)
from fpl_agent.snapshot import StaleSnapshotError
from fpl_agent.workflow.checkpoint import UNVERIFIED_APPLY, ApplyCheckpoint, ApplyPhase
from fpl_agent.workflow.store import Run, RunInProgress


class ApplyConflict(Exception):
    """The request cannot proceed in the current Approval or Apply state; the message says why."""


class ApprovalInvalid(ApplyConflict):
    """The approved Plan revision is no longer current: it needs a fresh Approval."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class Checkpoints(Protocol):
    """The workflow's durable checkpoint for the current Run (WorkflowService)."""

    def get_apply_checkpoint(self, run_id: str) -> ApplyCheckpoint | None: ...
    def save_apply_checkpoint(self, run_id: str, checkpoint: ApplyCheckpoint) -> None: ...
    def clear_apply_checkpoint(self, run_id: str) -> None: ...
    def latest_run_record(self) -> Run | None: ...


UNVERIFIED = UNVERIFIED_APPLY

# The steps each long action reports while it works (fpl_agent.actions).
CHECKING_FIT = "Checking the Plan still fits…"
SAVING_APPROVAL = "Saving the approved Plan…"
CHECKING_APPROVAL = "Checking the approved Plan is still current…"
RECORDING_ATTEMPT = "Recording the attempt before writing…"
WRITING = "Writing to FPL, then reading your team back…"
SAVING_RESULT = "Saving the result…"
READING_BACK = "Reading your team back from FPL…"


def fpl_unreadable_message(error: BaseException) -> str:
    """A live check could not read FPL: what happened and what to do."""
    if isinstance(error, FplRateLimited):
        reason = "FPL is limiting requests"
    elif isinstance(error, FplApiError):
        reason = "FPL is unavailable"
    else:
        reason = f"FPL's data cannot be used yet ({error})"
    return (
        f"{reason}, so the Plan could not be checked. Nothing was changed. Check that the FPL "
        "website is up, wait a few minutes, then try again."
    )


def action_message(error: BaseException) -> str:
    """What stopped an Approval or Apply, in the words the page shows."""
    if isinstance(error, FplApiError | StaleSnapshotError):
        return fpl_unreadable_message(error)
    if isinstance(error, StalePlanError | ApprovalInvalid):
        return "This Plan no longer fits FPL's latest data: " + "; ".join(error.reasons) + "."
    if isinstance(error, ApplyConflict | ApprovalBudgetError | ChipError | ApplyError):
        return str(error)
    return f"It stopped unexpectedly ({type(error).__name__})."


class ApplyService:
    def __init__(
        self,
        data_dir: Path,
        *,
        review: ReviewService,
        checkpoints: Checkpoints,
        applier: PlanApplier | None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        actions: ActionTracker | None = None,
    ) -> None:
        self._dir = Path(data_dir)
        self._review = review
        self._checkpoints = checkpoints
        self._applier = applier
        self._now = now
        self.actions = actions or ActionTracker(now=now)
        self._lock = threading.RLock()
        # before_write attempts read back since this process started.
        self._recovered: set[str] = set()
        # True while a confirmed write is in flight, so it is not reported as interrupted.
        self.writing = False

    # ---- Approval ---------------------------------------------------------------------------

    def approve(self, plan_id: str, *, play_chip: bool) -> dict[str, Any]:
        """Record Approval of this exact Plan revision and Chip choice. Nothing is sent to FPL.

        FPL is read once, before the Apply lock is taken, so the Apply stage and Plan views stay
        responsive while it is read. Each step is reported as the `approve` action.
        """
        with self.actions.track(
            "approve", title="Approving the Plan", total=4, message=action_message
        ) as progress:
            with self._lock:
                started = self._apply_begun(plan_id)
                if started is not None:
                    # Apply of this revision has begun: keep its read-back and differences.
                    return self._view(started)
            self._review.check_approval(plan_id, play_chip)
            current = self._review.read_current(plan_id, include_team=True, step=progress.step)
            progress.step(CHECKING_FIT)
            reasons = self._review.upstream_reasons(plan_id, current=current)
            if reasons:
                self._refuse(plan_id, current, reasons)
            with self._lock:
                # FPL was read without the lock: an Apply may have begun meanwhile.
                started = self._apply_begun(plan_id)
                if started is not None:
                    return self._view(started)

                def gate(gameweek: int) -> None:
                    run = self._run()
                    if run.gameweek != gameweek:
                        raise ApplyConflict("Approve the Plan this Gameweek's Run produced.")
                    pending = self._checkpoints.get_apply_checkpoint(run.run_id)
                    if pending is not None and pending["phase"] == "before_write":
                        raise ApplyConflict(UNVERIFIED)

                approved = self._review.approve(
                    plan_id, play_chip=play_chip, gate=gate, current=current
                )
                progress.step(SAVING_APPROVAL)
                run = self._run()
                view = approved["view"]
                checkpoint: ApplyCheckpoint = {
                    "plan_id": plan_id,
                    "phase": "approved",
                    "approval": {
                        "gameweek": approved["gameweek"],
                        "approved_at": self._now().isoformat(),
                        "chip": view["chip"],
                        "plan": approved["plan"],
                        "team": approved["team"],
                        "changes": _changes(view),
                        "checklist": approved["checklist"],
                    },
                    "checklist_done": [],
                }
                self._save(run.run_id, checkpoint)
                return self._view(checkpoint)

    def _refuse(self, plan_id: str, current: CurrentFpl, reasons: list[str]) -> None:
        """An Approval found differences: adopt them from the same read and approve nothing."""
        found = self._review.refresh(plan_id, current)
        listed = list(dict.fromkeys([*found["reasons"], *reasons]))
        self._end_approval(plan_id, listed)
        raise StalePlanError(listed, {k: v for k, v in found.items() if k != "reasons"})

    def _end_approval(self, plan_id: str, reasons: list[str]) -> None:
        with self._lock:
            checkpoint = self._current()
            if checkpoint is not None and checkpoint["plan_id"] == plan_id and reasons:
                self._mark_stale(checkpoint, reasons)

    def change_plan(self, plan_id: str, edit: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """Make a Plan edit; a new revision withdraws the Approval. An applied team stays.

        Refused while a write may have reached FPL without a read-back. Runs under the same
        lock as Apply, so an edit and an Apply confirmation never interleave.
        """
        with self._lock:
            checkpoint = self._current()
            if checkpoint is not None and checkpoint["phase"] == "before_write":
                raise ApplyConflict(UNVERIFIED)
            plan = edit()
            if plan["id"] != plan_id:
                self.withdraw()
            return plan

    def withdraw(self) -> None:
        """The Plan changed after Approval: withdraw it. An applied FPL team is left as it is."""
        with self._lock:
            run = self._checkpoints.latest_run_record()
            if run is None or self._current() is None:
                return
            try:
                self._checkpoints.clear_apply_checkpoint(run.run_id)
            except (ValueError, RunInProgress) as error:
                raise ApplyConflict(str(error) or UNVERIFIED) from error

    # ---- Apply ------------------------------------------------------------------------------

    def state(self) -> dict[str, Any] | None:
        """The Apply stage. An attempt left before its read-back is checked against FPL first."""
        with self._lock:
            checkpoint = self._current()
            if checkpoint is None:
                return None
            if checkpoint["phase"] == "before_write" and (
                checkpoint["plan_id"] not in self._recovered
                or (checkpoint.get("outcome") or {}).get("status") == "writing"
            ):
                # After a restart or an uncertain outcome, FPL is read back before anything else.
                self._recovered.add(checkpoint["plan_id"])
                checkpoint = self._read_back(checkpoint)
            return self._view(checkpoint)

    def check(self, plan_id: str) -> dict[str, Any]:
        """Read the FPL team back and compare it with the approved Plan (no write)."""
        with self.actions.track(
            "apply", title="Checking FPL", total=2, message=action_message
        ) as progress:
            with self._lock:
                progress.step(READING_BACK)
                checkpoint = self._read_back(self._approved(plan_id))
                progress.step(CHECKING_APPROVAL)
                return self._view(checkpoint)

    def confirm(self, plan_id: str, *, check_id: str | None = None) -> dict[str, Any]:
        """The explicit Apply confirmation: write what remains of the approved Plan to FPL."""
        with self.actions.track(
            "apply", title="Applying to FPL", total=4, message=action_message
        ) as progress:
            with self._lock:
                progress.step(CHECKING_APPROVAL)
                checkpoint = self._approved(plan_id)
                phase = checkpoint["phase"]
                outcome = checkpoint.get("outcome") or {}
                if phase == "before_write":
                    raise ApplyConflict(UNVERIFIED)
                if phase == "verified":
                    raise ApplyConflict("FPL already matches the approved Plan.")
                if phase == "incomplete" and (
                    outcome.get("status") != "mismatch" or outcome.get("check_id") != check_id
                ):
                    raise ApplyConflict(
                        "Read the FPL team back and review the remaining differences before "
                        "confirming again."
                    )
                reasons = self._stored_reasons(checkpoint)
                if reasons:
                    self.withdraw()
                    raise ApprovalInvalid(reasons)
                if self._applier is None or self._applier.dry_run:
                    raise ApplyConflict(
                        "Dry run is on, so nothing is sent to FPL. Use the manual checklist, then "
                        "check FPL."
                    )
                run_id = self._run().run_id
                approval = checkpoint["approval"]
                plan, team, signed = self._prepare_write(checkpoint, self._applier.read_team)
                attempt: ApplyCheckpoint = {
                    **checkpoint,
                    "phase": "before_write",
                    "live_bank_after": plan.bank_after,
                    "outcome": {
                        "status": "writing",
                        "message": "Writing to FPL. The result is checked by reading FPL back.",
                        "attempted_at": self._now().isoformat(),
                    },
                }
                # The durable boundary: from here a restart starts with a read-back, never a write.
                progress.step(RECORDING_ATTEMPT)
                self.writing = True
                self._save(run_id, attempt)
                progress.step(WRITING)
                try:
                    result = self._applier.apply(
                        plan, team=team, chip=approval["chip"], before=signed
                    )
                except Exception as error:  # the write may have reached FPL: stay unverified
                    result = ApplyOutcome(
                        False,
                        f"The write ended unexpectedly ({type(error).__name__}); "
                        "the result is unverified.",
                        sent=True,
                        readback="unavailable",
                    )
                finally:
                    self.writing = False
                progress.step(SAVING_RESULT)
                after_phase = _phase_after(result.readback, sent=result.sent, previous=phase)
                updated: ApplyCheckpoint = {
                    **attempt,
                    "phase": after_phase,
                    "outcome": self._outcome(result.readback, result.message, result.differences),
                }
                if after_phase == "before_write":
                    updated["outcome"]["attempted_at"] = attempt["outcome"]["attempted_at"]
                self._save(run_id, updated)
                if result.sent or after_phase == "verified":
                    self._record_event(updated)
                return self._view(updated)

    def save_checklist(self, plan_id: str, done: list[int]) -> dict[str, Any]:
        """Keep the manual checklist's ticked steps with the Approval."""
        with self._lock:
            checkpoint = self._approved(plan_id)
            steps = {step["n"] for step in checkpoint["approval"]["checklist"]["steps"]}
            unknown = set(done) - steps
            if unknown:
                raise ApplyConflict(f"unknown checklist steps: {sorted(unknown)}")
            updated: ApplyCheckpoint = {**checkpoint, "checklist_done": sorted(set(done))}
            self._save(self._run().run_id, updated)
            return self._view(updated)

    # ---- helpers ----------------------------------------------------------------------------

    def _save(self, run_id: str, checkpoint: ApplyCheckpoint) -> None:
        try:
            self._checkpoints.save_apply_checkpoint(run_id, checkpoint)
        except ValueError as error:
            raise ApplyConflict(str(error)) from error
        except RunInProgress as error:
            raise ApplyConflict("A Run is working; Approval and Apply wait for it.") from error

    def _run(self) -> Run:
        run = self._checkpoints.latest_run_record()
        if run is None or not run.plan or run.status not in ("done", "paused"):
            raise ApplyConflict("Approve after a Run has produced this Gameweek's Plan.")
        return run

    def _current(self) -> ApplyCheckpoint | None:
        run = self._checkpoints.latest_run_record()
        if run is None:
            return None
        checkpoint = self._checkpoints.get_apply_checkpoint(run.run_id)
        return checkpoint if checkpoint is not None and "approval" in checkpoint else None

    def _apply_begun(self, plan_id: str) -> ApplyCheckpoint | None:
        """This revision's checkpoint once Apply has read FPL back, which Approval keeps."""
        started = self._current()
        if (
            started is not None
            and started["plan_id"] == plan_id
            and started["phase"] in ("incomplete", "verified")
        ):
            return started
        return None

    def _approved(self, plan_id: str) -> ApplyCheckpoint:
        checkpoint = self._current()
        if checkpoint is None:
            raise ApplyConflict("Approve the Plan before Apply.")
        if checkpoint["plan_id"] != plan_id:
            raise ApprovalInvalid(["This is not the approved Plan revision."])
        return checkpoint

    def _read_back(self, checkpoint: ApplyCheckpoint) -> ApplyCheckpoint:
        approval = checkpoint["approval"]
        differences: list[str] = []
        if self._applier is None:
            status, message, differences = "unavailable", "FPL sign-in is not configured.", []
        else:
            try:
                team = self._applier.read_team()
            except ApplyError as error:
                status, message, differences = "unavailable", str(error), []
            else:
                plan = _plan(approval)
                plan = replace(plan, bank_after=checkpoint.get("live_bank_after", plan.bank_after))
                differences = team_differences(plan, team, chip=approval["chip"])
                status = "mismatch" if differences else "matched"
                message = (
                    "FPL still differs from the approved Plan."
                    if differences
                    else "FPL read-back matches the approved Plan."
                )
        phase = _phase_after(status, sent=False, previous=checkpoint["phase"])
        updated: ApplyCheckpoint = {
            **checkpoint,
            "phase": phase,
            "outcome": self._outcome(status, message, differences),
        }
        if status == "unavailable":
            updated["outcome"]["message"] = (
                f"FPL could not be read back ({message}). Apply stays unverified until it can."
                if checkpoint["phase"] == "before_write"
                else f"FPL could not be read back ({message})."
            )
        self._save(self._run().run_id, updated)
        if phase == "verified" and checkpoint["phase"] != "verified":
            self._record_event(updated)
        return updated

    def _outcome(self, status: str, message: str, differences: Any) -> dict[str, Any]:
        return {
            "status": status,
            "message": message,
            "differences": list(differences),
            "checked_at": self._now().isoformat(),
            "check_id": uuid.uuid4().hex,
        }

    def _mark_stale(self, checkpoint: ApplyCheckpoint, reasons: list[str]) -> ApplyCheckpoint:
        """Keep the differences with an unstarted Approval; only a new Approval clears them.
        Once Apply has begun they are reported, and confirming again withdraws the Approval."""
        if checkpoint["phase"] != "approved":
            return checkpoint
        updated: ApplyCheckpoint = {**checkpoint, "stale_reasons": reasons}
        self._save(self._run().run_id, updated)
        return updated

    def _stored_reasons(self, checkpoint: ApplyCheckpoint) -> list[str]:
        """Why the approved revision no longer stands, without reading FPL.

        Once Apply has begun (incomplete), the review may rebuild its Plan from the squad that
        Apply itself changed, so Plan edits withdraw the Approval when they are made
        (`change_plan`) and are not looked for here.
        """
        if checkpoint["phase"] != "approved":
            return []
        try:
            current = self._review.current_plan_id()
        except Exception as error:
            return [f"Current FPL data could not be checked ({type(error).__name__})."]
        if current != checkpoint["plan_id"]:
            return ["The Plan changed after Approval."]
        return list(checkpoint.get("stale_reasons", []))

    def _prepare_write(
        self, checkpoint: ApplyCheckpoint, read_team: Callable[[], SignedInTeam]
    ) -> tuple[Plan, Team, SignedInTeam]:
        """Check the live squad, reprice outstanding transfers and keep that read for the write."""
        approval = checkpoint["approval"]
        plan_id, approved = checkpoint["plan_id"], checkpoint["phase"] == "approved"
        plan, before = _plan(approval), _team(approval)
        try:
            current = self._review.read_current(plan_id)
            signed = read_team()
            now, _, _ = signed.as_review_team()
            remaining = remaining_transfers(plan, before, signed)
            reasons: list[str] = []
            settled: set[int] = set()
            repriced: set[int] = set()
            sales = frozenset(t.out_id for t in remaining or ())
            live_plan = plan
            if remaining is not None:
                settled = {
                    i for t in plan.transfers if t not in remaining for i in (t.out_id, t.in_id)
                }
                repriced = {i for t in remaining for i in (t.out_id, t.in_id)}
                if current.snapshot.gameweek == plan.gameweek:
                    live_plan = reprice_plan(
                        replace(plan, transfers=remaining), current.snapshot, now
                    )
                    try:
                        check_bank_after(live_plan)
                    except ApprovalBudgetError:
                        self._review.save_repriced_plan(plan_id, live_plan, current.snapshot, now)
                        self.withdraw()
                        raise
            if approved:
                if remaining is None:
                    reasons.append("the FPL squad changed outside the approved Plan")
                elif len(remaining) == len(plan.transfers) and not same_team(
                    before, now, repriced_sales=sales
                ):
                    reasons.append("the current FPL squad, bank, or free transfers changed")
            reasons += self._review.upstream_reasons(
                plan_id,
                current=current,  # the squad is compared above
                every_change=approved,
                settled=frozenset(settled),
                repriced=frozenset(repriced),
            )
            if reasons and approved:
                self._review.refresh(plan_id, replace(current, team=now))
        except StalePlanError as error:
            reasons = error.reasons
        except UnknownPlanError:
            reasons = ["The Plan changed after Approval."]
        if reasons:
            self.withdraw()
            raise ApprovalInvalid(reasons)
        # If a previously attempted Apply has left the Plan's path, the applier reports
        # differences against the approved squad and writes nothing, as on a retry today.
        return live_plan, before if remaining is None else now, signed

    def _view(self, checkpoint: ApplyCheckpoint) -> dict[str, Any]:
        approval = checkpoint["approval"]
        reasons: list[str] = []
        if checkpoint["phase"] in ("approved", "incomplete"):
            reasons = self._stored_reasons(checkpoint)
        chip = approval["chip"]
        return {
            "plan_id": checkpoint["plan_id"],
            "gameweek": approval["gameweek"],
            "phase": checkpoint["phase"],
            "approved_at": approval["approved_at"],
            "chip": None if chip is None else {"name": chip, "label": label(chip)},
            "changes": {
                **approval["changes"],
                "bank_after": checkpoint.get("live_bank_after", approval["changes"]["bank_after"]),
            },
            "checklist": {
                **approval["checklist"],
                "done": list(checkpoint.get("checklist_done", [])),
            },
            "outcome": checkpoint.get("outcome"),
            "dry_run": self._applier is None or self._applier.dry_run,
            "transfers_write_verified": bool(
                self._applier is not None and self._applier.transfers_write_verified
            ),
            "valid": not reasons,
            "reasons": reasons,
        }

    def _record_event(self, checkpoint: ApplyCheckpoint) -> None:
        outcome = checkpoint.get("outcome") or {}
        entry = {
            "plan_id": checkpoint["plan_id"],
            "gameweek": checkpoint["approval"]["gameweek"],
            "applied_at": self._now().isoformat(),
            "success": checkpoint["phase"] == "verified",
            "message": outcome.get("message", ""),
        }
        self._dir.mkdir(parents=True, exist_ok=True)
        with (self._dir / "apply-events.jsonl").open("a") as file:
            file.write(json.dumps(entry) + "\n")


def _phase_after(readback: str, *, sent: bool, previous: ApplyPhase) -> ApplyPhase:
    """The Apply phase a read-back leaves: only a matching read-back completes Apply."""
    if readback == "matched":
        return "verified"
    if readback == "mismatch":
        return "incomplete"
    # Unavailable: a write that may have reached FPL stays unverified; otherwise nothing changed.
    return "before_write" if sent else previous


def _plan(approval: dict[str, Any]) -> Plan:
    return plan_from_doc(approval["plan"])


def _team(approval: dict[str, Any]) -> Team:
    raw = approval["team"]
    return Team(
        tuple(OwnedPlayer(**player) for player in raw["players"]),
        raw["bank"],
        raw["free_transfers"],
    )


def _changes(view: dict[str, Any]) -> dict[str, Any]:
    """The exact FPL changes shown before the Apply confirmation."""

    def person(player: dict[str, Any]) -> dict[str, Any]:
        return {"id": player["id"], "name": player["name"]}

    return {
        "transfers": [
            {
                "out": {**person(t["out"]), "price": t["out"]["price"]},
                "in": {**person(t["in"]), "price": t["in"]["price"]},
            }
            for t in view["transfers"]
        ],
        "xi": [person(p) for p in view["xi"]],
        "bench": [person(p) for p in view["bench"]],
        "captain": person(view["captain"]),
        "vice_captain": person(view["vice_captain"]),
        "hit_cost": view["hit_cost"],
        "bank_after": view["bank_after"],
    }
