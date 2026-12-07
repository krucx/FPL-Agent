"""Settings API safety, persistence, and current-run configuration."""

import json

from fastapi.testclient import TestClient

from fpl_agent.api import create_app


def test_settings_are_readable_and_persisted_to_existing_stores(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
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


def test_projection_settings_reject_invalid_strength_blend(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    initial = client.get("/api/settings").json()
    assert (
        client.put(
            "/api/settings", json={**initial, "projection_strength_blend_weight": 1.1}
        ).status_code
        == 422
    )


def test_settings_reject_unsafe_changes_and_protect_verification_fact(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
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
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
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
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    assert "auto_apply_unapproved" not in client.get("/api/preferences").json()["preferences"]
