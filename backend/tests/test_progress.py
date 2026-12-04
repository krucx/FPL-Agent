from fpl_agent.progress import RETROSPECTIVE_STAGES, RUN_STAGES, completed_percent


def test_run_progress_uses_stage_weights_and_reserves_completion_until_done():
    assert sum(stage.weight for stage in RUN_STAGES) == 100
    assert completed_percent({"fetch data"}) == RUN_STAGES[0].weight
    assert completed_percent({"fetch data", "project"}) == 40
    assert completed_percent(set()) == 0
    assert sum(stage.weight for stage in RETROSPECTIVE_STAGES) == 100
