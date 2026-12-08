import dataclasses
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from conftest import load
from fpl_agent.snapshot import Snapshot, SnapshotStore, StaleSnapshotError, build_snapshot, validate


def make(make_client):
    return build_snapshot(make_client())


def test_build_records_raw_responses_timestamps_and_gw(make_client, now):
    snap = make(make_client)
    assert snap.gameweek == 14
    assert snap.taken_at == now
    assert set(snap.responses) == {"/bootstrap-static/", "/fixtures/"}
    assert snap.responses["/fixtures/"].fetched_at == now
    assert snap.responses["/bootstrap-static/"].body == load("bootstrap-static.json")


def test_optional_minutes_history_is_part_of_the_snapshot(routes, transport, now):
    from fpl_agent.fpl_client import FplClient

    bootstrap = routes["/api/bootstrap-static/"]
    bootstrap["events"].append(
        {"id": 11, "finished": True, "data_checked": True, "deadline_time": "2026-11-20T10:00:00Z"}
    )
    for gameweek in (11, 12):
        routes[f"/api/event/{gameweek}/live/"] = {
            "elements": [{"id": 1, "stats": {"starts": 1, "minutes": 90}}]
        }
    client = FplClient(transport=transport, min_interval_s=0, wall_clock=lambda: now)

    snap = build_snapshot(client, include_recent_minutes=True)

    assert snap.responses["/event/11/live/"].body["elements"][0]["stats"] == {
        "starts": 1,
        "minutes": 90,
    }
    assert snap.responses["/event/12/live/"].body["elements"][0]["stats"] == {
        "starts": 1,
        "minutes": 90,
    }


def test_fresh_snapshot_validates(make_client, now):
    assert validate(make(make_client), now=now) == []


def test_refuses_when_deadline_passed(make_client, now):
    snap = make(make_client)
    problems = validate(snap, now=now + timedelta(days=2))
    assert "FPL has not opened Gameweek 15 yet" in problems
    assert any("older than" in p for p in problems)


def test_refuses_gw_number_mismatch(make_client, now):
    snap = make(make_client)
    bad = Snapshot(gameweek=13, taken_at=snap.taken_at, responses=snap.responses)
    assert any("Gameweek" in p and "13" in p for p in validate(bad, now=now))


def test_refuses_stale_data_timestamps(make_client, now):
    snap = make(make_client)
    assert any("older than" in p for p in validate(snap, now=now + timedelta(hours=2)))


def test_refuses_inconsistent_fixtures(make_client, now, routes):
    routes["/api/fixtures/"] = [f for f in routes["/api/fixtures/"] if f["event"] != 14]
    assert any("fixtures" in p for p in validate(make(make_client), now=now))


def test_refuses_timestamps_far_apart(make_client, now):
    snap = make(make_client)
    r = snap.responses["/fixtures/"]
    skewed = dataclasses.replace(r, fetched_at=r.fetched_at - timedelta(minutes=30))
    snap2 = Snapshot(14, snap.taken_at, {**snap.responses, "/fixtures/": skewed})
    assert any("apart" in p for p in validate(snap2, now=now, max_age=timedelta(hours=1)))


def test_store_roundtrip_and_latest(tmp_path, make_client):
    store = SnapshotStore(tmp_path, retain_gameweeks=5)
    snap = make(make_client)
    store.save(snap)
    loaded = store.latest()
    assert loaded == snap


def test_concurrent_snapshot_writes_do_not_share_a_temporary_file(tmp_path, make_client):
    snap = make(make_client)
    store = SnapshotStore(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(store.save, [snap] * 8))
    assert store.latest() == snap


def test_store_keeps_only_most_recent_gameweeks(tmp_path, make_client):
    store = SnapshotStore(tmp_path, retain_gameweeks=2)
    base = make(make_client)
    for gw in (10, 11, 12, 13):
        store.save(Snapshot(gw, base.taken_at, base.responses))
    assert store.gameweeks() == [12, 13]


def test_store_keeps_multiple_runs_inside_a_gameweek(tmp_path, make_client, now):
    store = SnapshotStore(tmp_path, retain_gameweeks=2)
    base = make(make_client)
    store.save(base)
    store.save(Snapshot(14, now + timedelta(hours=1), base.responses))
    assert len(store.paths(14)) == 2
    assert store.latest().taken_at == now + timedelta(hours=1)


def test_retention_must_be_positive(tmp_path):
    with pytest.raises(ValueError):
        SnapshotStore(tmp_path, retain_gameweeks=0)


def test_stale_error_lists_reasons():
    e = StaleSnapshotError(["a", "b"])
    assert "a" in str(e) and "b" in str(e)


def test_build_refuses_malformed_bootstrap_with_reason(make_client, routes):
    del routes["/api/bootstrap-static/"]["chips"]
    with pytest.raises(StaleSnapshotError, match="malformed"):
        make(make_client)


def test_build_refuses_when_no_next_gameweek(make_client, routes):
    for e in routes["/api/bootstrap-static/"]["events"]:
        e["is_next"] = False
    with pytest.raises(StaleSnapshotError, match="no next Gameweek"):
        make(make_client)


# ---- past a Deadline (#118) -------------------------------------------------------------------


def gw15_fixtures() -> list[dict]:
    return [
        {"id": 140 + i, "event": 15, "team_h": h, "team_a": a, "finished": False}
        for i, (h, a) in enumerate([(14, 6), (8, 2), (11, 3)])
    ]


def phase_client(routes, transport, clock, phase, at):
    from fpl_agent.fpl_client import FplClient
    from gw_phases import set_phase

    set_phase(routes["/api/bootstrap-static/"]["events"], phase)
    routes["/api/fixtures/"] = routes["/api/fixtures/"] + gw15_fixtures()
    return FplClient(
        transport=transport, monotonic=clock.monotonic, sleep=clock.sleep, wall_clock=lambda: at
    )


def test_live_snapshot_says_fpl_has_not_opened_the_next_gameweek_while_it_lags(
    routes, transport, clock
):
    from fpl_agent.snapshot import GameweekNotOpenError
    from fpl_agent.workflow.graph import live_snapshot
    from gw_phases import JUST_AFTER_DEADLINE

    client = phase_client(routes, transport, clock, "lagging", JUST_AFTER_DEADLINE)
    with pytest.raises(GameweekNotOpenError) as caught:
        live_snapshot(client, now=lambda: JUST_AFTER_DEADLINE)()
    assert caught.value.gameweek == 15
    assert caught.value.reasons == ["FPL has not opened Gameweek 15 yet"]
    assert "Deadline" not in str(caught.value)


@pytest.mark.parametrize("phase,at", [("live", "DURING_LIVE"), ("finished", "AFTER_FINISH")])
def test_live_snapshot_targets_the_next_gameweek_once_fpl_rolls_over(
    routes, transport, clock, phase, at
):
    import gw_phases
    from fpl_agent.workflow.graph import live_snapshot

    when = getattr(gw_phases, at)
    client = phase_client(routes, transport, clock, phase, when)
    snap = live_snapshot(client, now=lambda: when)()
    assert snap.gameweek == 15


def test_a_stored_snapshot_past_its_deadline_reports_the_gameweek_fpl_must_open(make_client):
    from gw_phases import JUST_AFTER_DEADLINE

    snap = make(make_client)
    problems = validate(snap, now=JUST_AFTER_DEADLINE, max_age=timedelta(days=1))
    assert problems == ["FPL has not opened Gameweek 15 yet"]


def test_live_snapshot_reuses_one_cached_client_so_back_to_back_checks_do_not_refetch(
    routes, transport, clock, requests_seen, monkeypatch
):
    """Opening Approval checks the Plan, then Confirm Approval checks it again (#175)."""
    import gw_phases
    from fpl_agent.fpl_client import FplClient
    from fpl_agent.workflow import graph

    when = gw_phases.DURING_LIVE
    phase_client(routes, transport, clock, "live", when)
    made: list[FplClient] = []

    def client() -> FplClient:
        made.append(
            FplClient(
                transport=transport,
                monotonic=clock.monotonic,
                sleep=clock.sleep,
                wall_clock=lambda: when,
            )
        )
        return made[-1]

    monkeypatch.setattr(graph, "FplClient", client)
    fetch = graph.live_snapshot(now=lambda: when)

    fetch()
    fetch()

    assert len(made) == 1
    assert len(requests_seen) == 2  # bootstrap-static and fixtures, read once
