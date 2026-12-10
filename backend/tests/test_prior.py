import pytest

from fpl_agent.plan import project
from fpl_agent.prior import (
    PRIOR_STRENGTH,
    PlayerPrior,
    band_fallback_priors,
    build_priors,
    prior_from_history_past,
    prior_weight,
)
from plan_helpers import GW, MID, snapshot, universe

LAST_SEASON = {
    "season_name": "2025/26",
    "total_points": 190,
    "minutes": 3000,
    "expected_goals": "10.0",
    "expected_assists": "6.0",
}


def test_prior_from_the_latest_season_in_history_past():
    older = {**LAST_SEASON, "season_name": "2024/25", "total_points": 10, "minutes": 900}
    prior = prior_from_history_past([older, LAST_SEASON])
    assert prior == PlayerPrior(
        points_per_90=pytest.approx(190 / 3000 * 90),
        minutes_share=pytest.approx(3000 / (38 * 90)),
        xg_per_90=pytest.approx(10 / 3000 * 90),
        xa_per_90=pytest.approx(6 / 3000 * 90),
    )


def test_no_history_or_no_minutes_gives_no_prior():
    assert prior_from_history_past([]) is None
    assert prior_from_history_past([{**LAST_SEASON, "minutes": 0}]) is None


def test_missing_expected_stats_leave_them_unset():
    prior = prior_from_history_past([{"total_points": 100, "minutes": 2000}])
    assert prior is not None and prior.xg_per_90 is None and prior.xa_per_90 is None


def test_weight_falls_as_matches_played_rise():
    weights = [prior_weight(n) for n in (0, 1, 3, 7, 15, 30)]
    assert weights[0] == 1.0
    assert weights == sorted(weights, reverse=True)
    assert prior_weight(PRIOR_STRENGTH) == pytest.approx(0.5)
    assert 0 < weights[-1] < 0.2


def _element(pid, pos, cost, minutes, points):
    return {
        "id": pid,
        "element_type": pos,
        "now_cost": cost,
        "minutes": minutes,
        "total_points": points,
    }


def test_new_player_falls_back_to_position_and_price_band_average():
    peers = [_element(i, MID, 65, 540, 36) for i in range(100, 105)]  # £6.5m band: 6 pts/ 90
    cheap = [_element(i, MID, 45, 540, 12) for i in range(200, 205)]  # £4.5m band: 2 pts/ 90
    newcomer = _element(1, MID, 66, 0, 0)
    priors = band_fallback_priors([newcomer, *peers, *cheap], finished=6, ids=[1])
    assert priors[1].points_per_90 == pytest.approx(6.0)
    assert priors[1].minutes_share == pytest.approx(540 / (6 * 90))


def test_thin_band_uses_other_prices_when_nobody_is_near():
    peers = [_element(i, MID, 45, 540, 12) for i in range(200, 205)]
    odd = _element(1, MID, 140, 0, 0)  # nobody else in the £14m band
    assert band_fallback_priors([odd, *peers], finished=6, ids=[1])[1].points_per_90 == (
        pytest.approx(2.0)
    )


def test_thin_band_takes_in_the_nearest_prices_not_the_cheapest_players():
    cheap = [_element(i, MID, 45, 540, 12) for i in range(200, 220)]
    premium = [_element(i, MID, cost, 540, 36) for i, cost in enumerate((95, 102, 125), start=300)]
    odd = _element(1, MID, 140, 0, 0)  # nobody else in the £14m band
    assert band_fallback_priors([odd, *cheap, *premium], finished=6, ids=[1])[1].points_per_90 == (
        pytest.approx(6.0)
    )


def test_no_fallback_before_any_match_is_finished():
    assert band_fallback_priors([_element(1, MID, 60, 0, 0)], finished=0, ids=[1]) == {}


def test_build_priors_uses_history_and_falls_back_for_new_players():
    elements = [_element(i, MID, 60, 450, 30) for i in range(100, 106)]
    elements += [_element(1, MID, 60, 0, 0), _element(2, MID, 60, 0, 0)]
    priors = build_priors(elements, {1: [LAST_SEASON], 2: []}, finished=5)
    assert priors[1].points_per_90 == pytest.approx(190 / 3000 * 90)  # own history
    assert priors[2].points_per_90 == pytest.approx(6.0)  # new to the league: band average
    assert set(priors) == {1, 2}


def _snap(ppg, minutes, priors, *, finished=0):
    players = universe()
    for p in players:
        if p["id"] == 11:
            p.update(form=str(ppg), points_per_game=str(ppg), minutes=minutes)
            p.update(total_points=ppg * minutes / 90)
    snap = snapshot(players)
    boot = snap.bootstrap
    for e in boot["events"]:
        e["finished"] = e["id"] <= finished
    return snap.with_priors(priors)


HOT_START = {11: PlayerPrior(points_per_90=3.0, minutes_share=1.0)}


def test_projection_shrinks_a_hot_start_toward_the_prior():
    raw = project(_snap(9.0, 90, {}, finished=1))[11].total
    shrunk = project(_snap(9.0, 90, HOT_START, finished=1))[11].total
    prior_only = project(_snap(3.0, 90, {}, finished=1))[11].total
    assert prior_only < shrunk < raw


def test_projection_trusts_the_season_as_matches_pile_up():
    def gap(minutes, finished):
        raw = project(_snap(9.0, minutes, {}, finished=finished))[11].total
        return raw - project(_snap(9.0, minutes, HOT_START, finished=finished))[11].total

    assert gap(90, 1) > gap(900, 10) > gap(2700, 30) > 0


def test_player_without_a_prior_projects_as_before():
    assert project(_snap(9.0, 90, {}, finished=1)) == project(
        _snap(9.0, 90, {99: PlayerPrior(3.0, 1.0)}, finished=1)
    )


def test_prior_can_be_switched_off():
    assert project(_snap(9.0, 90, HOT_START, finished=1), use_prior=False) == project(
        _snap(9.0, 90, {}, finished=1)
    )


def test_snapshot_store_round_trips_priors(tmp_path):
    from fpl_agent.snapshot import SnapshotStore

    store = SnapshotStore(tmp_path)
    path = store.save(_snap(2.0, 90, HOT_START, finished=1))
    assert store.load(path).priors == HOT_START
    assert GW  # fixture gameweek unchanged


# ---- fetching: only the squad and top candidates, cached for good, progress on a cold fetch ----

import json  # noqa: E402

from fpl_agent.prior_source import PriorSource, select_prior_targets  # noqa: E402


def test_targets_are_the_squad_plus_top_candidates_per_position():
    players = universe()
    for p in players:
        if p["id"] == 87:  # a forward nobody projects well
            p.update(form="0", points_per_game="0")
    snap = snapshot(players)
    ids = select_prior_targets(snap, squad_ids={87}, per_position=2)
    assert 87 in ids  # the squad is always fetched
    by_pos: dict[int, int] = {}
    for p in players:
        if p["id"] in ids and p["id"] != 87:
            by_pos[p["element_type"]] = by_pos.get(p["element_type"], 0) + 1
    assert set(by_pos.values()) == {2}
    assert len(ids) < len(players)


class _Client:
    def __init__(self):
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        pid = int(path.strip("/").split("/")[1])
        return type("R", (), {"body": {"history_past": [{**LAST_SEASON, "total_points": pid}]}})()


def test_history_is_fetched_once_cached_and_reports_progress(tmp_path):
    client, seen = _Client(), []
    source = PriorSource(client, tmp_path)
    first = source.history_past([11, 12], progress=lambda done, total: seen.append((done, total)))
    assert [r[0]["total_points"] for r in first.values()] == [11, 12]
    assert seen == [(0, 2), (1, 2), (2, 2)]
    again, quiet = PriorSource(client, tmp_path), []
    assert again.history_past([11, 12], progress=lambda d, t: quiet.append((d, t))) == first
    assert len(client.paths) == 2  # warm cache: no requests
    assert quiet == []  # nothing to wait for


def test_a_failed_fetch_leaves_the_player_without_a_prior(tmp_path):
    class Down(_Client):
        def get(self, path):
            raise RuntimeError("FPL down")

    assert PriorSource(Down(), tmp_path).history_past([11]) == {}
    assert not any(tmp_path.iterdir())


def test_cache_files_are_private_json(tmp_path):
    PriorSource(_Client(), tmp_path).history_past([11])
    (f,) = tmp_path.glob("*.json")
    assert json.loads(f.read_text())[0]["total_points"] == 11
    assert f.stat().st_mode & 0o077 == 0
