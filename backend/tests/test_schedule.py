from __future__ import annotations

import json
from datetime import datetime, timedelta

from fpl_agent.schedule import Scheduler, plan_stale_reasons
from fpl_agent.snapshot import build_snapshot


class Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


def test_missed_main_run_waits_for_owner_after_restart(tmp_path, make_client):
    snap = build_snapshot(make_client())
    deadline = snap.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(hours=25))
    starts: list[str] = []
    latest: dict[str, object] = {}

    def start_scheduler():
        return Scheduler(
            tmp_path,
            fetch_snapshot=lambda: snap,
            start_run=lambda: starts.append("automatic") or "auto-1",
            latest_run=lambda: latest or None,
            approved=lambda _gw, _plan: False,
            notify=lambda _notice: None,
            now=clock,
            continue_overdue_swipes=lambda _now: None,
        )

    start_scheduler().tick()
    clock.value = deadline - timedelta(hours=23)
    scheduler = start_scheduler()
    scheduler.tick()
    scheduler.tick()

    assert starts == []
    assert scheduler.missed_gameweek() == snap.gameweek
    scheduler = start_scheduler()
    scheduler.tick()
    assert scheduler.missed_gameweek() == snap.gameweek

    latest.update(
        run_id="owner-started",
        started_at=clock().isoformat(),
        status="done",
        gameweek=snap.gameweek,
    )
    assert scheduler.missed_gameweek() is None
    scheduler.tick()
    assert scheduler.missed_gameweek() is None
    assert starts == []


def test_auto_apply_runs_shortly_before_deadline_when_enabled_and_plan_is_safe(
    tmp_path, make_client
):
    snap = build_snapshot(make_client())
    deadline = snap.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(minutes=4))
    plan = {"hit_cost": 0, "chip": None}
    (tmp_path / "schedule.json").write_text(
        '{"14":{"main_started":true,"main_run_id":"run-1",'
        '"plan_notified":true,"plan":' + json.dumps(plan) + "}}"
    )
    calls: list[int] = []
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: snap,
        start_run=lambda: "run-1",
        latest_run=lambda: {"run_id": "run-1", "status": "done", "gameweek": 14, "plan": plan},
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
        auto_apply_enabled=lambda: True,
        auto_apply=lambda gw, _plan: calls.append(gw) or True,
    )

    scheduler.tick()

    assert calls == [14]
    assert any(notice["kind"] == "apply-success" for notice in notices)


def test_auto_apply_gate_blocks_hit_plans(tmp_path, make_client):
    snap = build_snapshot(make_client())
    deadline = snap.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(minutes=4))
    plan = {"hit_cost": 4, "chip": None}
    (tmp_path / "schedule.json").write_text(
        '{"14":{"main_started":true,"main_run_id":"run-1",'
        '"plan_notified":true,"plan":' + json.dumps(plan) + "}}"
    )
    calls: list[int] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: snap,
        start_run=lambda: "run-1",
        latest_run=lambda: {"run_id": "run-1", "status": "done", "gameweek": 14, "plan": plan},
        approved=lambda _gw, _plan: False,
        notify=lambda _notice: None,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
        auto_apply_enabled=lambda: True,
        auto_apply=lambda gw, _plan: calls.append(gw) or True,
    )

    scheduler.tick()

    assert calls == []


def test_scheduled_run_completion_is_not_hidden_by_a_later_run(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(hours=25))
    notices: list[dict] = []
    runs = {
        "scheduled": {"run_id": "scheduled", "status": "done", "gameweek": 14},
    }
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: "scheduled",
        latest_run=lambda: {"run_id": "manual", "status": "done", "gameweek": 14},
        get_run=lambda run_id: runs.get(run_id),
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
    )

    clock.value = deadline - timedelta(hours=23)
    scheduler.tick()

    assert [notice["kind"] for notice in notices] == ["plan-ready"]


def test_three_hour_check_keeps_plan_and_approval_when_no_trigger(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    now = Clock(deadline - timedelta(hours=2, minutes=30))
    (tmp_path / "schedule.json").write_text(
        '{"14":{"main_started":true,"plan_notified":true,"plan":{},"elements":{},"approved":true}}'
    )
    runs: list[str] = []
    checks: list[datetime] = []
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: runs.append("run") or "run-2",
        latest_run=lambda: {"status": "done", "gameweek": 14},
        approved=lambda _gw, _plan: True,
        recheck=lambda _plan, _before, _after: (checks.append(now()), [])[1],
        notify=notices.append,
        now=now,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()

    assert checks == [now()]
    assert runs == []
    assert notices == []
    assert '"approved": true' in (tmp_path / "schedule.json").read_text()


def test_recheck_triggers_on_plan_player_status_or_target_price_rise():
    plan = {
        "starting_xi": [10],
        "bench": [20],
        "transfers": [{"in_id": 99, "buy_price": 50}],
    }
    baseline = {
        10: {"status": "a", "now_cost": 50},
        20: {"status": "a", "now_cost": 40},
        99: {"status": "a", "now_cost": 50},
    }
    changed_status = {**baseline, 10: {"status": "i", "now_cost": 50}}
    assert plan_stale_reasons(plan, baseline, changed_status) == ["Player 10 status changed"]
    price_rise = {**baseline, 99: {"status": "a", "now_cost": 55}}
    assert plan_stale_reasons(plan, baseline, price_rise) == [
        "target 99 rose above its planned price"
    ]
    unrelated_price = {**baseline, 20: {"status": "a", "now_cost": 45}}
    assert plan_stale_reasons(plan, baseline, unrelated_price) == []


def test_recheck_runs_with_saved_rules_and_notifies_only_after_plan_changes(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    now = Clock(deadline - timedelta(hours=2, minutes=30))
    old_plan = {"captain": 10, "transfers": []}
    (tmp_path / "schedule.json").write_text(
        '{"14":{"main_started":true,"main_run_id":"run-main",'
        '"plan_notified":true,"rechecked":false,"plan":{"captain":10,"transfers":[]},'
        '"elements":{},"rules":{"horizon":2},"approved":true}}'
    )
    latest = [{"run_id": "run-main", "status": "done", "gameweek": 14, "plan": old_plan}]
    runs: list[dict] = []
    notices: list[dict] = []
    swipes: list[datetime] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: "unexpected-main",
        start_recheck=lambda rules: runs.append(dict(rules)) or "run-recheck",
        latest_run=lambda: latest[0],
        approved=lambda _gw, _plan: True,
        recheck=lambda _plan, _before, _after: ["status changed"],
        notify=notices.append,
        now=now,
        continue_overdue_swipes=swipes.append,
    )

    scheduler.tick()
    latest[0] = {
        "run_id": "run-recheck",
        "status": "done",
        "gameweek": 14,
        "plan": {"captain": 20, "transfers": []},
    }
    scheduler.tick()

    assert runs == [{"horizon": 2}]
    assert swipes == [now(), now()]
    assert [notice["kind"] for notice in notices] == ["plan-changed"]


def test_unapproved_plan_gets_one_urgent_reminder_with_manual_fallback(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    now = Clock(deadline - timedelta(hours=1))
    (tmp_path / "schedule.json").write_text(
        '{"14":{"main_started":true,"main_run_id":"run-1",'
        '"plan_notified":true,"rechecked":true,"plan":{"transfers":[]},"elements":{}}}'
    )
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: "unexpected",
        latest_run=lambda: {
            "run_id": "run-1",
            "gameweek": 14,
            "status": "done",
            "plan": {"transfers": []},
        },
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=now,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()
    scheduler.tick()

    assert [notice["kind"] for notice in notices] == ["still-unapproved"]
    assert notices[0]["urgent"] is True
    assert notices[0]["manual_fallback"]["url"] == "https://fantasy.premierleague.com/transfers"


def test_deadline_without_completed_plan_notifies_and_does_not_start_a_run(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    now = Clock(deadline)
    runs: list[str] = []
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: runs.append("run") or "run-1",
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=now,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()

    assert runs == []
    assert [notice["kind"] for notice in notices] == ["failure"]
    assert "No FPL changes were made" in notices[0]["body"]
    assert notices[0]["manual_fallback"]["url"] == "https://fantasy.premierleague.com/transfers"


def test_configured_main_run_lead_uses_fpl_deadline(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    (tmp_path / "scheduler.json").write_text('{"main_lead_hours":12}')
    now = Clock(deadline - timedelta(hours=23))
    runs: list[str] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: runs.append("run") or "run-1",
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=lambda _notice: None,
        now=now,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()
    assert runs == []
    now.value = deadline - timedelta(hours=11)
    scheduler.tick()

    assert runs == ["run"]


def test_scheduler_retries_a_failed_main_start_on_the_next_tick(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(hours=25))
    starts = 0
    notices: list[dict] = []

    def start_run():
        nonlocal starts
        starts += 1
        if starts == 1:
            raise RuntimeError("temporary")
        return "run-2"

    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=start_run,
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
    )

    clock.value = deadline - timedelta(hours=23)
    scheduler.tick()
    scheduler.tick()

    import json

    state = json.loads((tmp_path / "schedule.json").read_text())["14"]
    assert starts == 2
    assert state["main_run_id"] == "run-2"
    assert [notice["kind"] for notice in notices] == ["failure"]


def test_scheduler_retries_snapshot_fetch_then_notifies_if_all_attempts_fail(tmp_path):
    clock = Clock(datetime(2026, 12, 4, 12, 0))
    attempts = 0
    sleeps: list[float] = []
    notices: list[dict] = []

    def fetch_snapshot():
        nonlocal attempts
        attempts += 1
        raise RuntimeError("temporary")

    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=fetch_snapshot,
        start_run=lambda: "unused",
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=clock,
        sleep=sleeps.append,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()

    assert attempts == 3
    assert sleeps == [10, 10]
    assert [notice["kind"] for notice in notices] == ["failure"]
    assert notices[0]["manual_fallback"]["url"] == "https://fantasy.premierleague.com/transfers"


def test_snapshot_retry_recovers_without_a_failure_notification(tmp_path, make_client, now):
    scheduled_snapshot = build_snapshot(make_client())
    attempts = 0
    sleeps: list[float] = []
    notices: list[dict] = []

    def fetch_snapshot():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("temporary")
        return scheduled_snapshot

    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=fetch_snapshot,
        start_run=lambda: "run-1",
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=lambda: now,
        sleep=sleeps.append,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()

    assert attempts == 3
    assert sleeps == [10, 10]
    assert notices == []


def test_main_run_fetch_failure_notifies_even_without_a_gameweek(tmp_path, make_client):
    scheduled_snapshot = build_snapshot(make_client())
    deadline = scheduled_snapshot.rules.next_deadline
    assert deadline is not None
    clock = Clock(deadline - timedelta(hours=25))
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: "run-failed",
        latest_run=lambda: {
            "run_id": "run-failed",
            "status": "failed",
            "gameweek": None,
            "failure": {"message": "Could not get current FPL data"},
        },
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
    )

    clock.value = deadline - timedelta(hours=23)
    scheduler.tick()

    assert [notice["kind"] for notice in notices] == ["failure"]
    assert "Could not get current FPL data" in notices[0]["body"]


def test_wake_after_a_previous_deadline_reports_the_missed_gameweek(tmp_path, make_client, now):
    scheduled_snapshot = build_snapshot(make_client())
    (tmp_path / "schedule.json").write_text(
        '{"last_seen_gameweek":13,"13":{"deadline":"2026-12-04T11:00:00+00:00",'
        '"main_started":false,"plan_notified":false}}'
    )
    notices: list[dict] = []
    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=lambda: scheduled_snapshot,
        start_run=lambda: "run-current",
        latest_run=lambda: None,
        approved=lambda _gw, _plan: False,
        notify=notices.append,
        now=lambda: now,
        continue_overdue_swipes=lambda _now: None,
    )

    scheduler.tick()

    assert any("Gameweek 13" in notice["title"] for notice in notices)
    assert any("No FPL changes were made" in notice["body"] for notice in notices)


# ---- past a Deadline (#118) -------------------------------------------------------------------


def test_scheduler_moves_to_the_next_gameweek_deadline_and_says_when_the_live_one_finishes(
    tmp_path,
):
    from fpl_agent.snapshot import GameweekNotOpenError
    from gw_phases import JUST_AFTER_DEADLINE
    from plan_helpers import LIVE_TAKEN, rolled_snapshot, snapshot

    gw14_deadline = datetime.fromisoformat("2026-12-05T11:00:00+00:00")
    gw15_deadline = datetime.fromisoformat("2026-12-12T13:30:00+00:00")
    clock = Clock(gw14_deadline - timedelta(hours=25))
    source: list[object] = [snapshot()]
    runs: list[str] = []
    latest: dict[str, object] = {}
    notices: list[dict] = []

    def fetch():
        if isinstance(source[0], Exception):
            raise source[0]
        return source[0]

    def start_run() -> str:
        run_id = f"run-{len(runs) + 1}"
        runs.append(run_id)
        return run_id

    scheduler = Scheduler(
        tmp_path,
        fetch_snapshot=fetch,
        start_run=start_run,
        latest_run=lambda: latest or None,
        approved=lambda _gw, _plan: True,
        notify=notices.append,
        now=clock,
        continue_overdue_swipes=lambda _now: None,
        sleep=lambda _s: None,
    )

    clock.value = gw14_deadline - timedelta(hours=23)
    scheduler.tick()
    assert runs == ["run-1"]
    latest.update(run_id="run-1", status="done", gameweek=14, plan={"gameweek": 14})
    scheduler.tick()

    # FPL lags behind the Deadline: retry quietly, no failure and no expired Gameweek report
    clock.value = JUST_AFTER_DEADLINE
    source[0] = GameweekNotOpenError(15)
    scheduler.tick()
    assert not [n for n in notices if n["kind"] == "failure"]

    # rolled over: the next Gameweek's own Deadline drives the 24 h run
    clock.value = LIVE_TAKEN
    source[0] = rolled_snapshot()
    scheduler.tick()
    assert runs == ["run-1"]
    clock.value = gw15_deadline - timedelta(hours=23)
    scheduler.tick()
    assert runs == ["run-1", "run-2"]
    latest.update(run_id="run-2", status="done", gameweek=15, plan={"gameweek": 15})
    scheduler.tick()
    assert [n["title"] for n in notices if n["kind"] == "plan-ready"] == [
        "Gameweek 14 Plan ready",
        "Gameweek 15 Plan ready",
    ]

    # Gameweek 14's final data arrives: one notification that a refreshed Plan is one click away
    clock.value = gw15_deadline - timedelta(hours=22)
    source[0] = rolled_snapshot(finished=True, taken=clock.value)
    scheduler.tick()
    scheduler.tick()
    refresh = [n for n in notices if n["kind"] == "plan-refresh"]
    assert len(refresh) == 1
    assert refresh[0]["title"] == "Gameweek 14 has finished"
    assert "Gameweek 15" in refresh[0]["body"] and "one click away" in refresh[0]["body"]
    assert not [n for n in notices if n["kind"] == "failure"]
