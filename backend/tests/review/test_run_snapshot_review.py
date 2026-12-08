"""The Plan, Approval and Apply of a Run (#178).

Revisits read what the Run kept and never FPL. Before Approval and before Apply, FPL is read
again, and every difference in prices, availability or the squad is shown and rechecked.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.applier import PlanApplier, SignedInTeam
from fpl_agent.fpl_client import FplApiError, FplRateLimited
from fpl_agent.snapshot import SnapshotStore
from plan_helpers import GW, OWNED_IDS, owned_players, player, snapshot, universe
from run_support import finish_run

TEST_NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
STAR = player(99, 3, 4, ppg=9.0)  # the Plan's transfer in
UNUSED = OWNED_IDS[-1]


def roster(**changes: dict) -> list[dict]:
    """The league, with `p<id>={...}` overrides standing for what FPL changed."""
    return [{**p, **changes.get(f"p{p['id']}", {})} for p in owned_players(universe()) + [STAR]]


class Fpl:
    """The live FPL the app reads, counting every read."""

    def __init__(self) -> None:
        self.players, self.reads, self.error = roster(), 0, None

    def __call__(self):
        self.reads += 1
        if self.error is not None:
            raise self.error
        return snapshot(self.players)


def write_team(data_dir: Path, **overrides: object) -> None:
    by_id = {p["id"]: p for p in roster()}
    team = {
        "bank": 0,
        "free_transfers": 1,
        "captain": 10,
        "vice_captain": 20,
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    (data_dir / "team.json").write_text(json.dumps({**team, **overrides}))


@pytest.fixture
def fpl() -> Fpl:
    return Fpl()


@pytest.fixture
def client(tmp_path: Path, fpl: Fpl) -> TestClient:
    write_team(tmp_path)
    SnapshotStore(tmp_path)  # the Run saves its own Snapshot
    finish_run(tmp_path, snapshot(roster()), lambda: TEST_NOW)
    return TestClient(
        create_app(tmp_path, now=lambda: TEST_NOW, fetch_snapshot=fpl),
        base_url="http://localhost",
    )


def review(client: TestClient) -> dict:
    response = client.get("/api/review")
    assert response.status_code == 200, response.text
    return response.json()


def price_of(body: dict, pid: int) -> int:
    """FPL's price of a player as the review shows it."""
    return next(p["price"] for p in body["swap_candidates"] if p["id"] == pid)


def approvals(tmp_path: Path) -> bool:
    return (tmp_path / "approvals.jsonl").exists()


# ---- revisits -------------------------------------------------------------------------------


def test_revisiting_the_plan_and_its_player_lists_never_reads_fpl(client, fpl):
    first = review(client)
    fpl.players = roster(p99={"now_cost": 99})

    again = review(client)
    client.post("/api/review/revalidate").raise_for_status()
    players = client.get("/api/players").json()
    client.get("/api/preferences/options").raise_for_status()

    assert again == first and first["gameweek"] == GW
    assert next(p["price"] for p in players["players"] if p["id"] == 99) == STAR["now_cost"] / 10
    assert fpl.reads == 0


def test_a_restart_still_serves_the_runs_data_and_the_owners_edits(client, fpl, tmp_path):
    plan = review(client)["plan"]
    edited = client.post(
        f"/api/plans/{plan['id']}/edit", json={"captain": plan["vice_captain"]["id"]}
    ).json()
    fpl.players = roster(p99={"now_cost": 99})

    restarted = TestClient(
        create_app(tmp_path, now=lambda: TEST_NOW, fetch_snapshot=fpl),
        base_url="http://localhost",
    )

    assert review(restarted)["plan"]["id"] == edited["id"]
    assert fpl.reads == 0


# ---- before Approval ------------------------------------------------------------------------


def test_the_check_before_approval_reads_fpl_live_and_finds_nothing_new(client, fpl):
    pid = review(client)["plan"]["id"]

    result = client.post(f"/api/plans/{pid}/check").json()

    assert result == {"valid": True, "reasons": []} and fpl.reads == 1


def test_a_difference_that_leaves_the_plan_standing_is_shown_and_adopted(client, fpl):
    before = review(client)
    pid = before["plan"]["id"]
    fpl.players = roster(**{f"p{UNUSED}": {"now_cost": price_of(before, UNUSED) + 1}})

    result = client.post(f"/api/plans/{pid}/check").json()

    assert result["valid"] is True and result["plan_changed"] is False
    assert any(f"P{UNUSED} price changed" in reason for reason in result["reasons"])
    assert result["replacement"]["id"] == pid
    assert price_of(review(client), UNUSED) == price_of(before, UNUSED) + 1
    # Leaving the screen does not lose them: they are listed until the Plan is approved.
    assert client.post(f"/api/plans/{pid}/check").json()["reasons"] == result["reasons"]
    assert client.post(f"/api/plans/{pid}/approve").status_code == 200
    assert client.post(f"/api/plans/{pid}/check").json() == {"valid": True, "reasons": []}


def test_approve_shows_a_difference_instead_of_approving_over_it(client, fpl, tmp_path):
    before = review(client)
    pid = before["plan"]["id"]
    fpl.players = roster(**{f"p{UNUSED}": {"now_cost": price_of(before, UNUSED) + 1}})

    response = client.post(f"/api/plans/{pid}/approve")

    assert response.status_code == 409 and not approvals(tmp_path)
    detail = response.json()["detail"]
    assert any("price changed" in r for r in detail["reasons"])
    assert (detail["valid"], detail["plan_changed"]) == (True, False)
    assert detail["replacement"]["id"] == pid
    # The same read is what the review now shows, with the differences listed until approved.
    shown = review(client)
    assert price_of(shown, UNUSED) == price_of(before, UNUSED) + 1
    assert shown["plan"]["changes"] == detail["reasons"] and fpl.reads == 1
    assert client.post(f"/api/plans/{pid}/approve").status_code == 200
    assert review(client)["plan"]["changes"] == [] and fpl.reads == 2


def test_approve_offers_the_rechecked_plan_from_the_same_read(client, fpl, tmp_path):
    pid = review(client)["plan"]["id"]
    fpl.players = roster(p99={"status": "i", "chance_of_playing_next_round": 0})

    detail = client.post(f"/api/plans/{pid}/approve").json()["detail"]

    assert (detail["valid"], detail["plan_changed"], fpl.reads) == (False, True, 1)
    assert review(client)["plan"]["id"] == detail["replacement"]["id"] != pid
    assert not approvals(tmp_path)


def test_a_difference_that_changes_the_plan_offers_the_rechecked_plan(client, fpl, tmp_path):
    pid = review(client)["plan"]["id"]
    fpl.players = roster(p99={"status": "i", "chance_of_playing_next_round": 0})

    result = client.post(f"/api/plans/{pid}/check").json()

    assert result["valid"] is False and result["plan_changed"] is True
    assert any("P99's availability changed" in r for r in result["reasons"])
    assert review(client)["plan"]["id"] == result["replacement"]["id"] != pid
    assert client.post(f"/api/plans/{pid}/approve").status_code == 409
    assert not approvals(tmp_path)


def test_a_squad_change_since_the_run_is_a_difference(client, tmp_path):
    pid = review(client)["plan"]["id"]
    write_team(tmp_path, bank=15)  # the live account the app re-reads

    result = client.post(f"/api/plans/{pid}/check").json()

    assert result["valid"] is False
    assert "the current FPL squad, bank, or free transfers changed" in result["reasons"]
    assert review(client)["current_team"]["bank"] == 15


@pytest.mark.parametrize(
    "error, says",
    [
        (FplApiError("FPL API unreachable: ConnectError"), "FPL is unavailable"),
        (FplRateLimited("/fixtures/", 30), "FPL is limiting requests"),
    ],
)
@pytest.mark.parametrize("action", ["check", "approve"])
def test_when_fpl_cannot_be_read_nothing_is_approved_and_the_steps_are_given(
    client, fpl, tmp_path, error, says, action
):
    pid = review(client)["plan"]["id"]
    fpl.error = error

    response = client.post(f"/api/plans/{pid}/{action}")

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert says in detail and "wait a few minutes, then try again" in detail
    assert not approvals(tmp_path)
    assert review(client)["plan"]["id"] == pid  # the revisit still works from the Run


# ---- before Apply ---------------------------------------------------------------------------


class Account:
    """The signed-in team the applier reads and writes; nothing leaves the test."""

    def __init__(self) -> None:
        self.reads, self.saved = 0, []

    def my_team(self, _team_id=None) -> SignedInTeam:
        self.reads += 1
        prices = {p["id"]: p["now_cost"] for p in roster()}
        picks = [{"element": i, "position": n, "selling_price": prices[i]}
                 for n, i in enumerate(OWNED_IDS, start=1)]  # fmt: skip
        return SignedInTeam(7, {"picks": picks, "transfers": {"bank": 0, "limit": 1}, "chips": []})

    def save_picks(self, _team_id, payload) -> None:
        self.saved.append(payload)


def approved(tmp_path: Path, fpl: Fpl, account: Account) -> tuple[TestClient, str]:
    write_team(tmp_path)
    finish_run(tmp_path, snapshot(roster()), lambda: TEST_NOW)
    client = TestClient(
        create_app(
            tmp_path,
            now=lambda: TEST_NOW,
            fetch_snapshot=fpl,
            plan_applier=PlanApplier(account, dry_run=False),  # type: ignore[arg-type]
        ),
        base_url="http://localhost",
    )
    pid = review(client)["plan"]["id"]
    client.post(f"/api/plans/{pid}/approve").raise_for_status()
    return client, pid


def squad_with(swaps: dict[int, int]) -> list[dict]:
    prices = {p["id"]: p["now_cost"] for p in roster()}
    return [{"id": swaps.get(i, i), "selling_price": prices[swaps.get(i, i)]} for i in OWNED_IDS]


def confirm(client: TestClient, pid: str):
    return client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})


def test_revisiting_apply_reads_nothing_from_fpl(tmp_path, fpl):
    account = Account()
    client, _pid = approved(tmp_path, fpl, account)
    fpl.reads = account.reads = 0

    view = client.get("/api/apply").json()

    assert view["phase"] == "approved" and view["valid"] is True
    assert (fpl.reads, account.reads) == (0, 0)


def test_apply_writes_nothing_over_a_difference_and_shows_it_at_approval(tmp_path, fpl):
    account = Account()
    client, pid = approved(tmp_path, fpl, account)
    fpl.players = roster(**{f"p{UNUSED}": {"now_cost": 1}})
    fpl.reads = 0

    response = confirm(client, pid)

    assert response.status_code == 409 and fpl.reads == 1
    reasons = response.json()["detail"]["reasons"]
    assert any(f"P{UNUSED} price changed" in r for r in reasons)
    assert account.saved == [] and client.get("/api/apply").status_code == 404
    # Approval opens on the data Apply read, with what changed, and approves in one press.
    assert review(client)["plan"]["changes"] == reasons
    assert client.post(f"/api/plans/{pid}/approve").status_code == 200


def test_a_squad_changed_outside_the_plan_blocks_apply(tmp_path, fpl):
    account = Account()
    client, pid = approved(tmp_path, fpl, account)
    write_team(tmp_path, bank=15)

    response = confirm(client, pid)

    assert response.status_code == 409
    assert (
        "the current FPL squad, bank, or free transfers changed"
        in (response.json()["detail"]["reasons"])
    )
    assert account.saved == []


def test_the_plans_own_transfers_made_by_hand_do_not_block_apply(tmp_path, fpl):
    account = Account()
    client, pid = approved(tmp_path, fpl, account)
    (move,) = client.get("/api/apply").json()["changes"]["transfers"]
    swap = {move["out"]["id"]: move["in"]["id"]}
    write_team(tmp_path, players=squad_with(swap), free_transfers=0)
    fpl.players = roster(p99={"now_cost": STAR["now_cost"] + 5})  # after it was bought

    response = confirm(client, pid)

    assert response.status_code == 200, response.text


def test_differences_found_at_approval_withdraw_the_earlier_one_until_approved_again(tmp_path, fpl):
    client, pid = approved(tmp_path, fpl, Account())
    fpl.players = roster(**{f"p{UNUSED}": {"now_cost": 1}})

    assert client.post(f"/api/plans/{pid}/approve").status_code == 409
    assert client.get("/api/apply").json()["valid"] is False
    again = client.post(f"/api/plans/{pid}/approve")

    assert again.status_code == 200 and again.json()["valid"] is True
    assert client.get("/api/apply").json()["reasons"] == []


def test_apply_keeps_the_approval_when_fpl_cannot_be_read(tmp_path, fpl):
    account = Account()
    client, pid = approved(tmp_path, fpl, account)
    fpl.error = FplRateLimited("/fixtures/", 30)

    response = confirm(client, pid)

    assert response.status_code == 503 and "FPL is limiting requests" in response.json()["detail"]
    assert account.saved == []
    assert client.get("/api/apply").json()["valid"] is True
