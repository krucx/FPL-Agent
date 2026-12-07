from pathlib import Path

from fpl_agent.api import serve
from fpl_agent.api.app import _is_approved


def test_container_app_factory_enables_scheduler(monkeypatch):
    seen = {}
    app = object()
    monkeypatch.setattr(
        serve,
        "create_app",
        lambda data_dir, **options: seen.update(data_dir=data_dir, **options) or app,
    )
    assert serve.create_runtime_app() is app
    assert seen == {"data_dir": Path("/data"), "schedule_enabled": True, "review_url": "/"}


def test_changed_plan_requires_an_approval_after_the_recheck(tmp_path):
    (tmp_path / "approvals.jsonl").write_text(
        '{"gameweek":14,"plan_id":"old-plan","approved_at":"2026-12-04T12:00:00+00:00"}\n'
    )
    assert _is_approved(tmp_path, 14, None)  # edits to the original Plan remain approved
    (tmp_path / "schedule.json").write_text(
        '{"14":{"plan_changed":true,"recheck_completed_at":"2026-12-04T13:00:00+00:00"}}'
    )
    assert not _is_approved(tmp_path, 14, None)
    with (tmp_path / "approvals.jsonl").open("a") as f:
        f.write('{"gameweek":14,"plan_id":"new-plan","approved_at":"2026-12-04T13:02:00+00:00"}\n')

    assert _is_approved(tmp_path, 14, None)
