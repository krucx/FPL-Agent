"""Paired comparison of two replay variants over the same Gameweeks."""

import pytest

from fpl_evals.season import ReplayVariant, compare, summarise


def _season(variant, points_by_gameweek, hits=None):
    hits = hits or {}
    rows = [
        {
            "gameweek": gw,
            "agent_points": points,
            "alpha_vs_owner_actual": points - 50,
            "alpha_vs_owner_plan": points - 50,
            "alpha_vs_keep_team": points - 50,
            "effects": {"captain": 0, "hits": hits.get(gw, 0), "chip": 0, "transfers": 0},
            "source_errors": [],
        }
        for gw, points in points_by_gameweek.items()
    ]
    return summarise(ReplayVariant(variant, "test"), rows, skipped=[])


def test_comparison_reports_per_gameweek_difference_mean_standard_error_and_split():
    base = _season("baseline", {2: 50, 3: 60, 9: 40, 10: 70})
    variant = _season("other", {2: 54, 3: 55, 9: 40, 10: 65, 11: 30})

    result = compare(base, variant)

    # Only Gameweeks both variants replayed are paired; GW11 has no partner.
    assert [(row["gameweek"], row["difference"]) for row in result["gameweeks"]] == [
        (2, 4),
        (3, -5),
        (9, 0),
        (10, -5),
    ]
    assert result["overall"]["gameweeks"] == 4
    assert result["overall"]["mean_difference"] == pytest.approx(-1.5)
    assert result["overall"]["standard_error"] == pytest.approx(2.1794, abs=1e-4)
    assert result["early"]["mean_difference"] == pytest.approx(-0.5)
    assert result["early"]["standard_error"] == pytest.approx(4.5)
    assert result["later"]["mean_difference"] == pytest.approx(-2.5)
    assert result["later"]["standard_error"] == pytest.approx(2.5)
    assert result["unpaired_gameweeks"] == [11]


def test_standard_error_is_absent_for_a_single_pair():
    result = compare(_season("a", {2: 50}), _season("b", {2: 55}))

    assert result["overall"]["mean_difference"] == 5
    assert result["overall"]["standard_error"] is None
    assert result["later"] == {"gameweeks": 0, "mean_difference": None, "standard_error": None}


def test_hit_weeks_are_counted_from_the_gameweek_rows():
    season = _season(
        "baseline",
        {gw: 50 for gw in range(2, 10)},
        hits={2: -4, 3: -4, 4: -4, 5: -4, 6: -8},
    )

    assert season["hit_weeks"] == 5
    assert season["hit_points"] == -24


def test_season_replay_plans_every_variant_on_the_same_gameweeks_without_llm_calls():
    from fpl_agent.workflow.preferences import Preferences
    from history_fixture import workflow_history

    from fpl_evals.season import VARIANTS, replay_season

    def load(gameweek):
        if gameweek == 1:
            raise ValueError("Gameweek 1 has no prior squad in current-season FPL history")
        return workflow_history(gameweek)

    results = replay_season(
        load, [1, 2, 3], Preferences(), [VARIANTS["baseline"], VARIANTS["blind"]]
    )

    for name in ("baseline", "blind"):
        season = results[name]
        assert [row["gameweek"] for row in season["gameweeks"]] == [2, 3]
        assert season["skipped"] == [
            {
                "gameweek": 1,
                "reason": "ValueError: Gameweek 1 has no prior squad in current-season FPL history",
            }
        ]
        assert season["llm_calls"] == 0
        assert all(row["plan_schema_valid"] for row in season["gameweeks"])
        assert all(row["owner_actual_points"] == 60 for row in season["gameweeks"])
    assert compare(results["baseline"], results["blind"])["overall"]["gameweeks"] == 2


def test_the_replay_may_buy_from_the_whole_candidate_pool():
    """A live Run buys only accepted cards; nobody swipes in this replay."""
    from fpl_agent.workflow.preferences import Preferences
    from history_fixture import workflow_history

    from fpl_evals.season import VARIANTS, replay_season

    def load(gameweek):
        history = workflow_history(gameweek)
        raw = history.raw
        star = {**raw["bootstrap"]["elements"][11], "id": 16, "web_name": "Star"}
        raw["bootstrap"]["elements"].append(star)
        raw["candidate_ids"].append(16)
        raw["player_history"][16] = [
            {**row, "minutes": 90, "total_points": 15} for row in raw["player_history"][12]
        ]
        history.actual_points[16], history.minutes_played[16] = 12, 90
        return history

    [row] = replay_season(load, [3], Preferences(), [VARIANTS["baseline"]])["baseline"]["gameweeks"]

    assert [bought for _sold, bought in row["transfers"]] == [16]
    assert row["captain"] == 16


def test_a_variant_patch_is_active_only_while_its_plan_is_made():
    from fpl_agent.workflow.preferences import Preferences
    from history_fixture import workflow_history

    from fpl_evals.season import ReplayVariant, replay_season

    entered = []

    class Patch:
        def __enter__(self):
            entered.append("in")

        def __exit__(self, *exc):
            entered.append("out")

    probe = ReplayVariant("probe", "test patch", patch=Patch)

    replay_season(workflow_history, [2, 3], Preferences(), [probe])

    assert entered == ["in", "out", "in", "out"]


def test_minutes_and_strength_variants_run_alone_and_together_at_both_weights():
    from fpl_evals.season import VARIANTS

    assert VARIANTS["minutes-from-starts"].minutes_from_starts is True
    assert VARIANTS["minutes-from-starts"].team_strength is False
    assert VARIANTS["team-strength"].minutes_from_starts is False
    assert VARIANTS["team-strength"].team_strength is True
    assert VARIANTS["team-strength"].strength_blend_weight == 0.5
    assert VARIANTS["team-strength-full"].strength_blend_weight == 1.0
    assert VARIANTS["minutes-and-team-strength"].minutes_from_starts is True
    assert VARIANTS["minutes-and-team-strength"].team_strength is True
    assert VARIANTS["minutes-and-team-strength-full"].strength_blend_weight == 1.0


def test_round_four_combined_variant_enables_prior_minutes_strength_and_hit_margin():
    from fpl_agent.workflow.preferences import HIT_EVIDENCE_SETTING

    from fpl_evals.season import VARIANTS

    combined = VARIANTS["round-four-combined"]
    assert combined.prior is True
    assert combined.minutes_from_starts is True
    assert combined.team_strength is True
    assert combined.strength_blend_weight == 0.5
    assert HIT_EVIDENCE_SETTING not in combined.settings


def test_compare_command_prints_the_paired_summary_and_saves_both_seasons(
    monkeypatch, tmp_path, capsys
):
    import json

    from fpl_evals import cli

    calls = {}

    def fake_replay(client, *, data_dir, team_id, variants, gameweeks, preferences):
        calls.update(team_id=team_id, variants=[v.name for v in variants], gameweeks=gameweeks)
        return {
            "baseline": _season("baseline", {2: 50, 9: 60}),
            "blind": _season("blind", {2: 46, 9: 63}),
        }

    monkeypatch.setattr(cli, "replay_from_fpl", fake_replay)
    output = tmp_path / "compare.json"

    code = cli.main(
        [
            "--data-dir",
            str(tmp_path),
            "compare",
            "baseline",
            "blind",
            "--team-id",
            "7",
            "--gameweeks",
            "2-9",
            "--output",
            str(output),
        ],
        client=object(),
    )

    printed = capsys.readouterr().out
    assert code == 0
    assert calls == {
        "team_id": 7,
        "variants": ["baseline", "blind"],
        "gameweeks": list(range(2, 10)),
    }
    assert "blind minus baseline" in printed
    assert "All: N=2, mean difference -0.50, standard error 3.50" in printed
    assert "Early (GW2-8): N=1, mean difference -4.00, standard error n/a" in printed
    assert "Later (GW9 on): N=1, mean difference +3.00" in printed
    saved = json.loads(output.read_text())
    assert saved["comparison"]["overall"]["mean_difference"] == -0.5
    assert set(saved["seasons"]) == {"baseline", "blind"}


def test_a_variant_with_an_unknown_availability_mode_is_rejected_when_declared():
    with pytest.raises(ValueError, match="unknown availability mode"):
        ReplayVariant("typo", "test", availability="estimate")


def test_variant_settings_reach_the_replay_store_and_older_variants_keep_the_margin_off():
    from fpl_agent.workflow.preferences import HIT_EVIDENCE_SETTING

    from fpl_evals.season import VARIANTS

    for name in ("baseline", "blind", "prior"):
        assert VARIANTS[name].settings == {HIT_EVIDENCE_SETTING: False}
    for name in (
        "minutes-from-starts",
        "team-strength",
        "team-strength-full",
        "minutes-and-team-strength",
        "minutes-and-team-strength-full",
    ):
        assert VARIANTS[name].settings == {HIT_EVIDENCE_SETTING: False}
    assert HIT_EVIDENCE_SETTING not in VARIANTS["prior-hits"].settings
    assert VARIANTS["prior-hits"].prior is True


def test_a_variant_setting_is_written_to_the_store_before_the_plan(monkeypatch):
    from fpl_agent.workflow.preferences import Preferences
    from fpl_agent.workflow.store import AgentStore
    from history_fixture import workflow_history

    from fpl_evals.season import ReplayVariant, replay_season

    seen = []
    original = AgentStore.set_setting

    def spy(self, key, value):
        seen.append((key, value))
        return original(self, key, value)

    monkeypatch.setattr(AgentStore, "set_setting", spy)
    probe = ReplayVariant("probe", "settings", settings={"hit_evidence_margin": False})

    replay_season(workflow_history, [2], Preferences(), [probe])

    assert ("hit_evidence_margin", False) in seen
