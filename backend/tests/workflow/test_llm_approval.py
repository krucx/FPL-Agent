"""Approval warnings from a complete Run using the production CLI adapters."""

import json
import sys
import time
from datetime import UTC, datetime
from functools import partial

import pytest
from fastapi.testclient import TestClient
from wf_support import GOOD_EXPLANATION, NO_OPINION, league_snapshot

from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader, MissingCredentials
from fpl_agent.llm.backends import ClaudeCodeBackend, CodexBackend
from plan_helpers import team

FAKE_CLI = r"""
import json
import os
import re
import sys
import time
from pathlib import Path

args = sys.argv[1:]
claude = Path(sys.argv[0]).name == "claude"
mode = Path(os.environ["FPL_TEST_CLI_MODE"]).read_text()
prompt = sys.stdin.read()
schema = {}
if "--json-schema" in args:
    schema = json.loads(args[args.index("--json-schema") + 1])
if "--output-schema" in args:
    schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
fields = schema.get("properties", {})
piece = {"reasons": "shortlist", "summary": "explain", "risk_aversion": "interpret"}
asked = [name for field, name in piece.items() if field in fields]
if asked:
    with Path(os.environ["FPL_TEST_CLI_MODE"]).with_name("cli-calls").open("a") as log:
        log.write(asked[0] + "\n")
if "reasons" in fields:
    count = len(re.findall(r'''["']player_id["']\s*:''', prompt.split("Your previous answer")[0]))
    response = {"reasons": ["Form supports a closer look."] * count}
    if mode == "rejected":
        if not claude:
            sys.exit("CLI failed. Private diagnostic.")
        response = {"reasons": ["His form is 99.7."] * count}
    if mode == "ungrounded_claude" and claude:
        response = {"reasons": ["His form is 99.7."] * count}
    if mode == "xgi":
        response = {"reasons": ["The card reports xGI of 0."] * count}
    if mode == "shortlist_failed":
        sys.exit("CLI failed. Private diagnostic.")
elif "summary" in fields:
    response = json.loads(os.environ["FPL_TEST_EXPLANATION"])
    if mode == "invalid_claude" and claude:
        response = {"summary": 4}
    if mode == "limited":
        sys.exit("You've hit your usage limit. Private diagnostic.")
    if mode == "expired":
        sys.exit("Refresh token expired. Private diagnostic.")
    if mode == "timeout":
        time.sleep(10)
elif "risk_aversion" in fields:
    response = json.loads(os.environ["FPL_TEST_INTERPRETATION"])
else:
    response = None
if claude:
    print(json.dumps({"structured_output": response, "result": "OK"}))
else:
    Path(args[args.index("-o") + 1]).write_text(json.dumps(response) if response else "OK")
"""


class NoFplCredentials:
    def get(self):
        raise MissingCredentials("Synthetic FPL test")

    def set(self, _token):
        raise AssertionError("Synthetic FPL test cannot write credentials")


@pytest.fixture
def approval_run(tmp_path, monkeypatch):
    directory = tmp_path / "bin"
    directory.mkdir()
    mode = tmp_path / "cli-mode"
    mode.write_text("")
    monkeypatch.setenv("PATH", str(directory))
    monkeypatch.setenv("FPL_TEST_CLI_MODE", str(mode))
    monkeypatch.setenv("FPL_TEST_EXPLANATION", json.dumps(GOOD_EXPLANATION))
    monkeypatch.setenv("FPL_TEST_INTERPRETATION", json.dumps(NO_OPINION))
    monkeypatch.delenv("FPL_CLAUDE_OAUTH_TOKEN_FILE", raising=False)
    monkeypatch.delenv("FPL_CODEX_SUBSCRIPTION_ONLY", raising=False)
    monkeypatch.setenv("FPL_ODDS_API_KEY_FILE", str(tmp_path / "unused-odds-key"))
    monkeypatch.setattr(
        "fpl_agent.workflow.service.ClaudeCodeBackend", partial(ClaudeCodeBackend, timeout=1)
    )
    monkeypatch.setattr("fpl_agent.workflow.service.CodexBackend", partial(CodexBackend, timeout=1))
    for name in ("claude", "codex"):
        fake = directory / name
        fake.write_text(f"#!{sys.executable}\n{FAKE_CLI}")
        fake.chmod(0o700)
    snap = league_snapshot()
    owned = team()
    (tmp_path / "team.json").write_text(
        json.dumps(
            {
                "bank": owned.bank,
                "free_transfers": owned.free_transfers,
                "players": [
                    {"id": player.player_id, "selling_price": player.selling_price}
                    for player in owned.players
                ],
            }
        )
    )
    app = create_app(
        tmp_path,
        account_reader=FplAccountReader(NoFplCredentials()),
        run_team=lambda _: owned,
        fetch_snapshot=lambda: snap,
        now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
    )
    client = TestClient(app)
    assert client.put("/api/preferences", json={"strategy": "play it safe"}).is_success
    run_id = client.post("/api/runs").json()["run_id"]
    _wait_for_stage(client, run_id, "strategy")
    return client, run_id, mode


def _wait_for_stage(client: TestClient, run_id: str, stage: str):
    for _ in range(500):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["stage"] == stage and run["status"] != "running":
            return run
        assert run["status"] != "failed", run["failure"]
        time.sleep(0.01)
    pytest.fail(f"Run did not reach {stage}: {run}")


def _recompute_plan(client: TestClient, run_id: str):
    assert client.post(f"/api/runs/{run_id}/strategy", json={}).is_success
    swipes = _wait_for_stage(client, run_id, "swipes")
    assert client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).is_success
    plan = _wait_for_stage(client, run_id, "plan")
    assert plan["status"] == "done"
    review = client.get("/api/review")
    assert review.is_success, review.text
    warnings = review.json()["plan"]["warnings"]
    return swipes, plan, [w for w in warnings if w.startswith("Fallback used:")]


def test_successful_shortlist_recomputation_removes_its_previous_approval_warning(
    approval_run,
):
    client, run_id, mode = approval_run
    mode.write_text("shortlist_failed")
    _, _, warnings = _recompute_plan(client, run_id)
    assert len(warnings) == 1 and "Shortlist" in warnings[0]
    assert client.post("/api/settings/llm-status").json() == {
        "claude": "available",
        "codex": "available",
    }

    mode.write_text("")
    swipes, plan, warnings = _recompute_plan(client, run_id)

    assert swipes["shortlist"][0]["reason"] == "Form supports a closer look."
    assert plan["explanation"]["source"] == "llm"
    assert warnings == []


def test_shortlist_accepts_grounded_xgi_from_an_available_provider(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("xgi")

    swipes, _, warnings = _recompute_plan(client, run_id)

    assert swipes["shortlist"][0]["reason"] == "The card reports xGI of 0."
    assert warnings == []


def test_rejected_shortlist_replies_are_counted_and_explained_at_approval(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("rejected")

    _, plan, warnings = _recompute_plan(client, run_id)

    assert plan["explanation"]["source"] == "llm"
    assert plan["metrics"]["grounding_rejections"] == 2
    assert len(warnings) == 1
    assert "replies failed the FPL data checks" in warnings[0]
    assert "99.7" not in warnings[0]


@pytest.mark.parametrize(
    ("mode_name", "reason", "step"),
    [
        ("limited", "usage limit", "wait for the limit to reset"),
        ("expired", "sign-in expired", "make llm-login"),
        ("timeout", "timed out", "retry the Plan"),
    ],
)
def test_approval_names_the_explanation_failure_and_how_to_recover(
    approval_run, mode_name, reason, step
):
    client, run_id, mode = approval_run
    mode.write_text(mode_name)

    _, plan, warnings = _recompute_plan(client, run_id)

    assert plan["explanation"]["source"] == "deterministic"
    assert len(warnings) == 1
    assert reason in warnings[0]
    assert step in warnings[0]
    assert "Private diagnostic" not in warnings[0]


def test_call_budget_carries_past_the_swipes_pause(approval_run):
    client, run_id, _ = approval_run
    settings = client.get("/api/settings").json()
    assert client.put("/api/settings", json={**settings, "call_cap": 2}).is_success

    _, plan, warnings = _recompute_plan(client, run_id)

    assert plan["llm_calls"] == 2
    assert len(warnings) == 1
    assert "call cap was used up" in warnings[0]
    assert "raise the call cap in Settings" in warnings[0]


def test_an_available_alternate_provider_can_explain_the_plan(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("invalid_claude")

    _, plan, warnings = _recompute_plan(client, run_id)

    assert plan["explanation"]["source"] == "llm"
    assert warnings == []


def test_an_alternate_provider_can_ground_the_shortlist(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("ungrounded_claude")

    swipes, _, warnings = _recompute_plan(client, run_id)

    assert swipes["shortlist"][0]["reason"] == "Form supports a closer look."
    assert warnings == []
