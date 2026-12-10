import pytest

from fpl_agent.plan import project
from fpl_agent.prior import (
    PRIOR_STRENGTH,
    PlayerPrior,
    band_fallback_priors,
    build_priors,
    previous_season,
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


def test_only_last_season_makes_a_prior():
    old = {**LAST_SEASON, "season_name": "2014/15", "minutes": 30, "total_points": 6}
    assert prior_from_history_past([old], season="2025/26") is None
    assert prior_from_history_past([old, LAST_SEASON], season="2025/26") is not None
    events = [{"id": 1, "deadline_time": "2026-08-14T17:30:00Z"}]
    assert previous_season(events) == "2025/26"
    assert previous_season([{"id": 1}]) is None  # unknown: any season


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
    # own history of 3000 minutes, with 900 minutes of the band average (6) added
    assert priors[1].points_per_90 == pytest.approx((3000 * 5.7 + 900 * 6.0) / 3900)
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


# ---- small samples and players who stopped playing (#218) -------------------------------------


def _peers() -> list[dict]:
    """Six midfielders at £6.0m scoring 6 per 90, with 0.3 xG and 0.2 xA per 90."""
    rates = {"expected_goals_per_90": "0.3", "expected_assists_per_90": "0.2"}
    return [_element(i, MID, 60, 450, 30) | rates for i in range(100, 106)]


def _season(minutes: int, points: int, xg: str = "0", xa: str = "0") -> dict:
    return {
        "total_points": points,
        "minutes": minutes,
        "expected_goals": xg,
        "expected_assists": xa,
    }


def test_ninety_minutes_last_season_are_mostly_the_band_average():
    elements = [*_peers(), _element(1, MID, 60, 0, 0)]
    prior = build_priors(elements, {1: [_season(90, 18, xg="1.0", xa="1.0")]}, finished=5)[1]
    assert prior.points_per_90 == pytest.approx((90 * 18 + 900 * 6.0) / 990)
    assert prior.xg_per_90 == pytest.approx((90 * 1.0 + 900 * 0.3) / 990)
    assert prior.xa_per_90 == pytest.approx((90 * 1.0 + 900 * 0.2) / 990)
    assert prior.minutes_share == pytest.approx(90 / 3420)  # not pulled: he did not play


def test_a_full_season_stays_close_to_the_players_own_rate():
    elements = [*_peers(), _element(1, MID, 60, 0, 0)]
    prior = build_priors(elements, {1: [_season(3000, 270)]}, finished=5)[1]
    assert prior.points_per_90 == pytest.approx(8.1, abs=0.5)


def test_without_a_band_average_a_small_sample_is_no_prior():
    elements = [_element(1, MID, 60, 0, 0), _element(2, MID, 60, 0, 0)]
    history = {1: [_season(90, 18)], 2: [LAST_SEASON]}
    assert set(build_priors(elements, history, finished=0)) == {2}


def _after(finished, prior, *, everyone=None, **figures):
    """Player 11's Projection with `finished` Gameweeks played and these season figures."""
    players = universe()
    for p in players:
        p.update(everyone or {})
        if p["id"] == 11:
            p.update(figures)
    snap = snapshot(players)
    for e in snap.bootstrap["events"]:
        e["finished"] = e["id"] <= finished
    return project(snap.with_priors({} if prior is None else {11: prior}))[11]


NOTHING = {"minutes": 0, "form": "0", "points_per_game": "0", "clean_sheets": 0}


def test_a_player_who_has_not_played_this_season_projects_nothing():
    backup = PlayerPrior(points_per_90=2.7, minutes_share=0.92, xg_per_90=0.0, xa_per_90=0.01)
    assert _after(14, backup, **NOTHING).total == pytest.approx(0.0)


def test_a_regular_in_both_seasons_barely_changes():
    figures = {"minutes": 1200, "form": "5", "points_per_game": "5"}
    prior = PlayerPrior(points_per_90=5.0, minutes_share=0.9)
    average = {"minutes": 1200, "total_points": 67}  # the league scores as he does: 5 per 90
    with_prior = _after(14, prior, everyone=average, **figures).total
    without = _after(14, None, everyone=average, **figures).total
    assert with_prior == pytest.approx(without, rel=0.05)


def test_a_player_back_from_a_long_injury_gets_minutes_as_he_plays_them():
    prior = PlayerPrior(points_per_90=6.0, minutes_share=0.9)
    first_match = {"minutes": 90, "form": "6", "points_per_game": "6"}
    assert _after(14, prior, **NOTHING).total == pytest.approx(0.0)
    assert 0 < _after(15, prior, **first_match).total
    regular = {"minutes": 1350, "form": "6", "points_per_game": "6"}
    assert _after(15, prior, **first_match).total < _after(15, prior, **regular).total


def test_a_new_signing_with_no_history_leans_on_the_band_only_early():
    elements = [*_peers(), _element(1, MID, 60, 0, 0)]
    prior = build_priors(elements, {1: []}, finished=3)[1]
    assert _after(3, prior, **NOTHING).total > 0
    assert _after(14, prior, **NOTHING).total == pytest.approx(0.0)


@pytest.mark.parametrize("finished", [0, 1, 2, 3])
def test_early_in_the_season_the_prior_still_separates_players(finished):
    strong, weak = PlayerPrior(7.0, 0.9), PlayerPrior(2.0, 0.9)
    assert _after(finished, strong, **NOTHING).total > _after(finished, weak, **NOTHING).total > 0


# ---- fetching: only the squad and top candidates, cached for good, progress on a cold fetch ----

import json  # noqa: E402

from fpl_agent.fpl_client import FplApiError, FplRateLimited  # noqa: E402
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


def test_a_failing_fpl_is_given_up_on_and_cached_players_are_still_used(tmp_path):
    PriorSource(_Client(), tmp_path).history_past([50])

    class Down(_Client):
        def get(self, path):
            self.paths.append(path)
            raise FplApiError("down")

    client = Down()
    assert list(PriorSource(client, tmp_path).history_past([11, 12, 13, 14, 15, 50])) == [50]
    assert len(client.paths) == 3


def test_a_rate_limit_stops_the_fetch_at_once(tmp_path):
    class Limited(_Client):
        def get(self, path):
            self.paths.append(path)
            raise FplRateLimited(path)

    client = Limited()
    assert PriorSource(client, tmp_path).history_past([11, 12]) == {}
    assert len(client.paths) == 1


def test_a_slow_fpl_stops_at_the_time_budget_and_the_next_run_resumes(tmp_path):
    clock = [0.0]

    class Slow(_Client):
        def get(self, path):
            clock[0] += 60.0
            return super().get(path)

    source = PriorSource(Slow(), tmp_path, budget_s=100.0, monotonic=lambda: clock[0])
    assert list(source.history_past([11, 12, 13])) == [11, 12]
    assert list(PriorSource(_Client(), tmp_path).history_past([11, 12, 13])) == [11, 12, 13]
