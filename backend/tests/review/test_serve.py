from fpl_agent import cli
from fpl_agent.api import serve
from fpl_agent.api.app import _is_approved


def test_serve_binds_to_localhost_only(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(serve, "_run", lambda app, host, port: seen.update(host=host, port=port))
    assert cli.main(["--data-dir", str(tmp_path), "serve", "--port", "8123"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8123}


def test_scheduled_serve_enables_scheduler_and_stays_on_localhost(tmp_path, monkeypatch):
    seen = {}
    app = object()
    monkeypatch.setattr(
        serve,
        "create_app",
        lambda data_dir, schedule_enabled, review_url: (
            seen.update(enabled=schedule_enabled, review_url=review_url) or app
        ),
    )
    monkeypatch.setattr(
        serve, "_run", lambda actual, host, port: seen.update(app=actual, host=host, port=port)
    )

    assert cli.main(["--data-dir", str(tmp_path), "serve", "--scheduled"]) == 0

    assert seen == {
        "enabled": True,
        "review_url": "http://127.0.0.1:8000/review",
        "app": app,
        "host": "127.0.0.1",
        "port": 8000,
    }


def test_scheduled_serve_can_use_frontend_review_url(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setenv("FPL_REVIEW_URL", "http://localhost:8080/")
    monkeypatch.setattr(
        serve,
        "create_app",
        lambda data_dir, schedule_enabled, review_url: seen.update(review_url=review_url),
    )
    monkeypatch.setattr(serve, "_run", lambda *_args: None)

    assert cli.main(["--data-dir", str(tmp_path), "serve", "--scheduled"]) == 0

    assert seen["review_url"] == "http://localhost:8080/"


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
