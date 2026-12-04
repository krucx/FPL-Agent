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


def test_fresh_snapshot_validates(make_client, now):
    assert validate(make(make_client), now=now) == []


def test_refuses_when_deadline_passed(make_client, now):
    snap = make(make_client)
    problems = validate(snap, now=now + timedelta(days=2))
    assert any("Deadline" in p and "passed" in p for p in problems)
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
