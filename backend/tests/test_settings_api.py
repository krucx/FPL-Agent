"""Settings API safety, persistence, and current-run configuration."""

import json
import shlex

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.workflow.lessons import LessonEvidence
from plan_helpers import snapshot


def settings_client(data_dir):
    app = create_app(data_dir, fetch_snapshot=snapshot)
    return TestClient(app, base_url="http://localhost")


@pytest.mark.parametrize(
    ("diagnostic", "status"),
    [
        (None, "cli_missing"),
        ("Not logged in. Please run /login", "not_logged_in"),
        ("Refresh token expired [private test value]", "token_expired"),
        ("You've hit your limit · resets at noon", "usage_limit"),
        ("", "available"),
    ],
)
def test_subscription_check_reports_only_safe_statuses(tmp_path, monkeypatch, diagnostic, status):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.delenv("FPL_CLAUDE_OAUTH_TOKEN_FILE", raising=False)
    if diagnostic is not None:
        claude = bin_dir / "claude"
        body = shlex.quote(json.dumps({"is_error": bool(diagnostic), "result": diagnostic or "OK"}))
        claude.write_text(f"#!/bin/sh\nprintf '%s\\n' {body}\nexit {int(bool(diagnostic))}\n")
        claude.chmod(0o700)
        codex = bin_dir / "codex"
        command = (
            "#!/bin/sh\n"
            'while [ "$#" -gt 1 ] && [ "$1" != \'-o\' ]; do shift; done\n'
            'printf OK > "$2"\n'
        )
        if diagnostic:
            command = f"#!/bin/sh\nprintf '%s\\n' {shlex.quote(diagnostic)} >&2\nexit 1\n"
        codex.write_text(command)
        codex.chmod(0o700)

    client = settings_client(tmp_path)
    response = client.post("/api/settings/llm-status")
    assert response.status_code == 200
    assert response.json() == {"claude": status, "codex": status}
    # The page shows each subscription's check as it finishes (#175).
    progress = client.get("/api/actions/llm-check").json()
    assert progress["status"] == "succeeded" and progress["percent"] == 100
    assert {"Checked Claude Code", "Checked Codex"} <= set(progress["completed"])


def test_claude_reads_the_private_token_file_again_after_setup(tmp_path, monkeypatch):
    claude = tmp_path / "claude"
    claude.write_text(
        "#!/bin/sh\n"
        '[ "$CLAUDE_CODE_OAUTH_TOKEN" = "fake-subscription-token" ] || exit 1\n'
        """printf '%s\\n' '{"result":"OK"}'\n"""
    )
    claude.chmod(0o700)
    token = tmp_path / "claude-oauth-token"
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("FPL_CLAUDE_OAUTH_TOKEN_FILE", str(token))
    client = settings_client(tmp_path)

    assert client.post("/api/settings/llm-status").json()["claude"] == "not_logged_in"
    token.write_text("fake-subscription-token\n")
    assert client.post("/api/settings/llm-status").json()["claude"] == "available"


def test_settings_are_readable_and_persisted_to_existing_stores(tmp_path):
    client = settings_client(tmp_path)
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json()["dry_run"] is True
    assert initial.json()["call_cap"] == 12
    assert initial.json()["retry_cap"] == 3
    assert "auto_apply_unapproved" not in initial.json()
    assert initial.json()["projection_minutes_from_starts"] is True
    assert initial.json()["projection_team_strength"] is False
    assert initial.json()["projection_strength_blend_weight"] == 0.5

    changed = {
        **initial.json(),
        "reminder_minutes": 60,
        "call_cap": 8,
        "retry_cap": 2,
        "projection_minutes_from_starts": True,
        "projection_team_strength": True,
        "projection_strength_blend_weight": 0.8,
    }
    response = client.put("/api/settings", json=changed)
    assert response.status_code == 200
    assert json.loads((tmp_path / "llm.json").read_text())["call_cap"] == 8
    assert json.loads((tmp_path / "scheduler.json").read_text())["reminder_minutes"] == 60
    assert client.get("/api/settings").json()["call_cap"] == 8
    assert client.get("/api/settings").json()["projection_minutes_from_starts"] is True
    assert client.get("/api/settings").json()["projection_team_strength"] is True
    assert client.get("/api/settings").json()["projection_strength_blend_weight"] == 0.8


def test_the_master_lesson_switch_preserves_individual_choices(tmp_path):
    client = settings_client(tmp_path)
    store = client.app.state.workflow.store
    for gw in range(10, 15):
        store.save_lesson_evidence(
            gw,
            [
                LessonEvidence(1, "Bournemouth", 3, 20, 30, 1.0),
                LessonEvidence(2, "Arsenal", 2, 20, 30, 1.0),
            ],
        )
    client.put("/api/lessons/lesson-1-3-above", json={"enabled": False}).raise_for_status()
    settings = client.get("/api/settings").json()
    assert settings["lessons_enabled"] is True

    for enabled in (False, True):
        response = client.put("/api/settings", json={**settings, "lessons_enabled": enabled})
        assert response.json()["lessons_enabled"] is enabled
        lessons = client.get("/api/retrospectives").json()["lessons"]
        assert {lesson["id"]: lesson["enabled"] for lesson in lessons} == {
            "lesson-1-3-above": False,
            "lesson-2-2-above": True,
        }


def test_projection_settings_reject_invalid_strength_blend(tmp_path):
    client = settings_client(tmp_path)
    initial = client.get("/api/settings").json()
    assert (
        client.put(
            "/api/settings", json={**initial, "projection_strength_blend_weight": 1.1}
        ).status_code
        == 422
    )


def test_settings_reject_unsafe_changes_and_protect_verification_fact(tmp_path):
    client = settings_client(tmp_path)
    initial = client.get("/api/settings").json()
    assert (
        client.put("/api/settings", json={**initial, "reminder_minutes": 10000}).status_code == 422
    )
    assert (
        client.put("/api/settings", json={**initial, "transfers_write_verified": True}).status_code
        == 422
    )
    assert client.put("/api/settings", json={**initial, "dry_run": False}).status_code == 409
    assert client.get("/api/settings").json()["dry_run"] is True
    assert (
        client.put(
            "/api/settings", json={**initial, "dry_run": False, "confirm_live_writes": True}
        ).status_code
        == 200
    )
    live = client.get("/api/settings").json()
    assert live["dry_run"] is False
    assert client.put("/api/settings", json={**live, "dry_run": True}).status_code == 200


def test_auto_apply_cannot_be_turned_on_through_settings_or_preferences(tmp_path):
    """Auto-apply is removed (#153): neither API accepts it, and a stored value is ignored."""
    client = settings_client(tmp_path)
    initial = client.get("/api/settings").json()
    response = client.put("/api/settings", json={**initial, "auto_apply_unapproved": True})
    assert response.status_code == 422
    prefs = client.get("/api/preferences").json()["preferences"]
    response = client.put("/api/preferences", json={**prefs, "auto_apply_unapproved": True})
    assert response.status_code == 422


def test_a_stored_legacy_auto_apply_preference_is_dropped(tmp_path):
    from fpl_agent.workflow.store import AgentStore

    store = AgentStore(tmp_path / "agent.db")
    store._put("preferences", {"strategy": "keep it", "auto_apply_unapproved": True})

    assert store.load_preferences().strategy == "keep it"
    client = settings_client(tmp_path)
    assert "auto_apply_unapproved" not in client.get("/api/preferences").json()["preferences"]
