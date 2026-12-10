"""Approval warnings from a complete Run using the production CLI adapters."""

import json
import sys
import time
from datetime import UTC, datetime
from functools import partial

import pytest
from fastapi.testclient import TestClient
from wf_support import GOOD_EXPLANATION, NO_OPINION, league, league_snapshot

from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader, MissingCredentials
from fpl_agent.llm.backends import ClaudeCodeBackend, CodexBackend
from fpl_agent.shadow import DisabledOddsSource, ShadowLog
from plan_helpers import OWNED_IDS, fixtures, snapshot, team

FAKE_CLI = r"""
import json
import os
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
piece = {"views": "research", "sql": "query", "cards": "curate",
         "summary": "explain", "risk_aversion": "interpret"}
asked = [name for field, name in piece.items() if field in fields]
if asked:
    with Path(os.environ["FPL_TEST_CLI_MODE"]).with_name("cli-calls").open("a") as log:
        log.write(asked[0] + "\n")
searching = "views" in fields  # only the research node may use the web
if claude:
    assert args[args.index("--tools") + 1] == ("WebSearch,WebFetch" if searching else "")
    assert "--strict-mcp-config" in args
else:
    assert "--ignore-user-config" in args
    assert ('web_search="live"' if searching else 'web_search="disabled"') in args
    assert all(tool in args for tool in ("shell_tool", "unified_exec", "apps"))
if searching:
    if mode == "research_failed":
        sys.exit("CLI failed. Private diagnostic.")
    response = json.loads(os.environ.get("FPL_TEST_EXPERT_VIEWS", '{"views": []}'))
elif "sql" in fields:
    if mode == "shortlist_failed":
        sys.exit("CLI failed. Private diagnostic.")
    limit = "" if mode == "three_rounds" else " LIMIT 5"
    sql = "SELECT player_id, price FROM players WHERE in_pool = 1 ORDER BY player_id" + limit
    if mode == "outside_pool":
        sql = ("SELECT player_id, price FROM players WHERE in_pool = 1 OR player_id = 14 "
               "ORDER BY (player_id = 14) DESC, player_id LIMIT 5")
    if mode == "invalid_sql":
        sql = "PRAGMA table_info(players)"
    response = {"sql": sql, "last_query": mode != "three_rounds"}
elif "cards" in fields:
    results = json.loads(prompt.split("Query results: ")[1].splitlines()[0])
    response = {"cards": [
        {"player_id": pid, "reason": f"Costs £{price}m.",
         "citations": [{"round": len(results), "row": row}]}
        for row, pid, price in results[-1]["rows"][:5]
    ]}
    if mode in {"rejected", "outside_pool", "invalid_citation", "retry"}:
        if not claude:
            sys.exit("CLI failed. Private diagnostic.")
        if mode == "invalid_citation":
            response["cards"][0]["citations"][0]["row"] = 31
        if mode == "rejected" or (mode == "retry" and "Your previous answer" not in prompt):
            response["cards"][0]["reason"] = "Costs £14m."
    if mode == "ungrounded_claude" and claude:
        response["cards"][0]["reason"] = "Costs £99.7m."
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
def approval_run(tmp_path, monkeypatch, request):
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
    monkeypatch.setattr("fpl_agent.workflow.service.OddsApiSource", DisabledOddsSource)
    monkeypatch.setattr(
        "fpl_agent.workflow.service.ClaudeCodeBackend", partial(ClaudeCodeBackend, timeout=3)
    )
    monkeypatch.setattr("fpl_agent.workflow.service.CodexBackend", partial(CodexBackend, timeout=3))
    for name in ("claude", "codex"):
        fake = directory / name
        fake.write_text(f"#!{sys.executable}\n{FAKE_CLI}")
        fake.chmod(0o700)
    players = (
        [dict(p, points_per_game="9.0") if p["id"] not in OWNED_IDS else p for p in league()]
        if getattr(request, "param", False)
        else None
    )
    snap = league_snapshot(players)
    if getattr(request, "param", None) == "easy_c01":
        # Club C01 has easy fixtures, so a fixtures claim about its players holds.
        easy = [
            {**f, "team_h_difficulty": 2, "team_a_difficulty": 2}
            if 1 in (f["team_h"], f["team_a"])
            else f
            for f in fixtures()
        ]
        snap = snapshot(players, easy)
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
    for _ in range(1000):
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


def test_shortlist_curation_uses_three_capped_query_rounds_and_saves_the_evidence(
    approval_run,
):
    client, run_id, mode = approval_run
    mode.write_text("three_rounds")

    swipes, plan, warnings = _recompute_plan(client, run_id)
    audit = client.get(f"/api/runs/{run_id}/player-dataset").json()["curation"]

    assert len(audit["queries"]) == 3
    assert all(len(query["rows"]) == 30 and query["truncated"] for query in audit["queries"])
    assert len(swipes["shortlist"]) == 5
    assert all(card["picked_by"] == "llm" and "label" not in card for card in swipes["shortlist"])
    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."
    assert audit["cards"][0]["citations"] == [{"round": 3, "row": 1}]
    assert [card["player_id"] for card in audit["cards"]] == [
        row[0] for row in audit["queries"][2]["rows"][:5]
    ]
    assert plan["llm_calls"] == 7  # interpret, research, 3 queries, cards, explain
    assert warnings == []


@pytest.mark.parametrize("approval_run", [True], indirect=True)
def test_shadow_log_records_both_ranked_shortlists_for_the_run(approval_run, tmp_path):
    client, run_id, _ = approval_run
    swipes, _, _ = _recompute_plan(client, run_id)

    comparisons = [row for row in ShadowLog(tmp_path).read() if row["run_id"] == run_id]
    curated = sorted(
        (row for row in comparisons if row["curated_rank"]), key=lambda row: row["curated_rank"]
    )
    code = sorted(
        (row for row in comparisons if row["code_rank"]), key=lambda row: row["code_rank"]
    )
    assert [row["player_id"] for row in curated] == [
        card["player_id"] for card in swipes["shortlist"]
    ]
    assert [row["code_rank"] for row in code] == list(range(1, 9))
    assert {row["player_id"] for row in code} - {row["player_id"] for row in curated}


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

    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."
    assert plan["explanation"]["source"] == "llm"
    assert warnings == []


def test_shortlist_retries_an_ungrounded_number_then_accepts_the_corrected_reason(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("retry")

    swipes, plan, warnings = _recompute_plan(client, run_id)

    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."
    assert plan["metrics"]["grounding_rejections"] == 1
    assert warnings == []


@pytest.mark.parametrize("fault", ["rejected", "outside_pool", "invalid_citation"])
def test_rejected_shortlist_replies_are_counted_and_explained_at_approval(approval_run, fault):
    client, run_id, mode = approval_run
    mode.write_text(fault)

    swipes, plan, warnings = _recompute_plan(client, run_id)

    assert plan["explanation"]["source"] == "llm"
    assert plan["metrics"]["grounding_rejections"] == 2
    assert len(warnings) == 1
    assert "replies failed the FPL data checks" in warnings[0]
    assert all(card["label"] == "Picked by code" for card in swipes["shortlist"])
    audit = client.get(f"/api/runs/{run_id}/player-dataset").json()["curation"]
    assert audit["queries"] and all(card["picked_by"] == "code" for card in audit["cards"])


def test_a_query_refused_by_the_runner_preserves_the_attempt_and_uses_code(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("invalid_sql")

    swipes, _, warnings = _recompute_plan(client, run_id)

    assert all(card["label"] == "Picked by code" for card in swipes["shortlist"])
    audit = client.get(f"/api/runs/{run_id}/player-dataset").json()["curation"]
    assert audit["queries"][0]["sql"] == "PRAGMA table_info(players)"
    assert "refused" in audit["queries"][0]["error"]
    assert any("query runner refused" in w for w in warnings)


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
    assert client.put("/api/settings", json={**settings, "call_cap": 4}).is_success

    _, plan, warnings = _recompute_plan(client, run_id)

    assert plan["llm_calls"] == 4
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

    assert swipes["shortlist"][0]["reason"] == "Costs £4.5m."
    assert warnings == []


def _view(expert, link, players, *, published="2026-12-03", claim="fixtures"):
    return {
        "expert": expert,
        "publisher": f"{expert} Weekly",
        "link": link,
        "published": published,
        "readable": True,
        "picks": [
            {"player": name, "club": club, "reasons": [{"claim": claim, "text": "easy run"}]}
            for name, club in players
        ],
    }


EXPERT_VIEWS = {
    "views": [
        _view("Ann", "https://ann.example/gw15", [("Kamson", "C01"), ("Kbeson", "C03")]),
        _view("Bob", "https://bob.example/gw15", [("Kamson", "C01"), ("Kanson", "C01")]),
        _view("Old", "https://old.example/gw13", [("Kamson", "C01")], published="2026-11-20"),
    ]
}


@pytest.mark.parametrize("approval_run", ["easy_c01"], indirect=True)
def test_expert_views_are_checked_stored_with_the_run_and_shown_on_cards(approval_run, monkeypatch):
    client, run_id, _ = approval_run
    monkeypatch.setenv("FPL_TEST_EXPERT_VIEWS", json.dumps(EXPERT_VIEWS))

    swipes, _, _ = _recompute_plan(client, run_id)
    stored = client.get(f"/api/runs/{run_id}/player-dataset").json()

    experts = stored["experts"]
    assert experts["researched"] is True
    assert [v["expert"] for v in experts["views"]] == ["Ann", "Bob"]
    (dropped,) = experts["dropped"]
    assert dropped["name"] == "Kbeson" and dropped["expert"] == "Ann"
    assert "good fixtures" in dropped["why"] and dropped["link"] == "https://ann.example/gw15"
    assert [s["expert"] for s in experts["skipped"]] == ["Old"]
    # Kept views are Player dataset columns: two independent experts back Kamson only.
    columns = [c["name"] for c in stored["columns"]]
    by_player = {row[columns.index("player_id")]: row for row in stored["rows"]}
    assert by_player[12][columns.index("expert_count")] == 2
    assert by_player[13][columns.index("expert_count")] == 0
    # Cards name their sources with links; players without two experts have none.
    cards = {card["player_id"]: card for card in swipes["shortlist"]}
    assert [(s["expert"], s["link"]) for s in cards[12]["experts"]] == [
        ("Ann", "https://ann.example/gw15"),
        ("Bob", "https://bob.example/gw15"),
    ]
    assert all(card["experts"] == [] for pid, card in cards.items() if pid != 12)
    assert swipes["expert_notice"] is None


def test_failed_research_leaves_cards_without_expert_input(approval_run):
    client, run_id, mode = approval_run
    mode.write_text("research_failed")

    swipes, plan, _ = _recompute_plan(client, run_id)
    stored = client.get(f"/api/runs/{run_id}/player-dataset").json()

    assert stored["experts"]["researched"] is False and stored["experts"]["notice"]
    assert swipes["expert_notice"].startswith("Expert research failed. ")
    assert swipes["shortlist"] and all(card["experts"] == [] for card in swipes["shortlist"])
    assert all(card["picked_by"] == "llm" for card in swipes["shortlist"])  # data and Lessons only
    assert plan["status"] == "done"


@pytest.mark.parametrize("approval_run", ["easy_c01"], indirect=True)
def test_refresh_expert_views_searches_again_and_marks_swipes_and_plan_stale(
    approval_run, monkeypatch
):
    client, run_id, _ = approval_run
    monkeypatch.setenv("FPL_TEST_EXPERT_VIEWS", json.dumps({"views": []}))
    swipes, plan, _ = _recompute_plan(client, run_id)
    log = client.app.state.data_dir / "cli-calls"
    researched = log.read_text().split().count("research")
    assert researched == 1
    assert client.get(f"/api/runs/{run_id}/player-dataset").json()["experts"]["views"] == []
    assert all(card["experts"] == [] for card in swipes["shortlist"])
    assert swipes["expert_notice"] == "No expert advice found for this Gameweek."

    # A Strategy change reuses the stored research: it is made once per Run.
    assert client.post(f"/api/runs/{run_id}/strategy", json={}).is_success
    _wait_for_stage(client, run_id, "swipes")
    assert log.read_text().split().count("research") == researched

    monkeypatch.setenv("FPL_TEST_EXPERT_VIEWS", json.dumps(EXPERT_VIEWS))
    assert client.post(f"/api/runs/{run_id}/expert-views/refresh").is_success
    refreshed = _wait_for_stage(client, run_id, "swipes")

    assert log.read_text().split().count("research") == researched + 1
    assert [
        v["expert"]
        for v in client.get(f"/api/runs/{run_id}/player-dataset").json()["experts"]["views"]
    ] == ["Ann", "Bob"]
    assert refreshed["stages"]["swipes"] == "waiting" and refreshed["stages"]["plan"] == "stale"
    cards = {card["player_id"]: card for card in refreshed["shortlist"]}
    assert len(cards[12]["experts"]) == 2
    assert refreshed["expert_notice"] is None


def test_refresh_expert_views_needs_a_run_that_has_paused(approval_run):
    client, run_id, _ = approval_run
    assert client.post(f"/api/runs/{run_id}/expert-views/refresh").status_code == 409
    assert client.post("/api/runs/unknown/expert-views/refresh").status_code == 409


@pytest.mark.parametrize("approval_run", ["easy_c01"], indirect=True)
def test_the_scheduled_recheck_reruns_research_and_curation(approval_run, monkeypatch):
    client, run_id, _ = approval_run
    _recompute_plan(client, run_id)
    log = client.app.state.data_dir / "cli-calls"
    before = log.read_text().split()
    monkeypatch.setenv("FPL_TEST_EXPERT_VIEWS", json.dumps(EXPERT_VIEWS))

    # The scheduler starts a Run with the saved rules, exactly as app.py wires its recheck.
    rules = client.get(f"/api/runs/{run_id}").json()["rules"]
    recheck_id = client.app.state.workflow.start_run(rules_override=dict(rules))
    _wait_for_stage(client, recheck_id, "swipes")

    added = log.read_text().split()[len(before) :]
    assert "research" in added and "curate" in added
    stored = client.get(f"/api/runs/{recheck_id}/player-dataset").json()
    assert stored["experts"]["researched"] and stored["experts"]["views"]
