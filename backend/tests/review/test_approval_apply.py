"""Approval and the separate Apply confirmation, through the HTTP API.

A fake signed-in FPL account sits behind the real applier: nothing reaches FPL, and every test
can see exactly which writes were sent.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.applier import ApplyError, PlanApplier, SignedInTeam, transfer_payload
from fpl_agent.chips import ChipAdvice, ChipReport
from fpl_agent.fpl_client import FplClient
from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow.graph import live_snapshot
from plan_helpers import GW, OWNED_IDS, owned_players, player, snapshot, universe
from run_support import finish_run

TEST_NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
WEAK_CAPTAIN = OWNED_IDS[1]  # the starting captain is a player the Plan will not captain


class FakeAccount:
    """The owner's FPL team. A picks save changes it; nothing leaves the test."""

    def __init__(self, players: list[dict]) -> None:
        prices = {p["id"]: p["now_cost"] for p in players}
        self.doc: dict = {
            "picks": [
                {
                    "element": pid,
                    "position": position,
                    "selling_price": prices[pid],
                    "is_captain": pid == WEAK_CAPTAIN,
                    "is_vice_captain": pid == OWNED_IDS[2],
                }
                for position, pid in enumerate(OWNED_IDS, start=1)
            ],
            "transfers": {"bank": 0, "limit": 1},
            "chips": [],
        }
        self.saved: list[dict] = []
        self.reads = 0
        self.read_error: Exception | None = None
        self.crash_on_save: BaseException | None = None
        self.save_error: ApplyError | None = None

    def my_team(self, _team_id=None) -> SignedInTeam:
        self.reads += 1
        if self.read_error is not None:
            raise self.read_error
        return SignedInTeam(789, json.loads(json.dumps(self.doc)))

    def save_picks(self, _team_id, payload) -> None:
        self.saved.append(payload)
        if self.save_error is not None:
            raise self.save_error
        prices = {p["element"]: p["selling_price"] for p in self.doc["picks"]}
        self.doc["picks"] = [{**p, "selling_price": prices[p["element"]]} for p in payload["picks"]]
        if payload["chip"]:
            self.doc["chips"].append(
                {"name": payload["chip"], "status_for_entry": "played", "event": GW}
            )
        if self.crash_on_save is not None:
            raise self.crash_on_save


def players(*extra: dict) -> list[dict]:
    return owned_players(universe()) + list(extra)


def write_data(data_dir: Path, roster: list[dict]) -> None:
    SnapshotStore(data_dir).save(snapshot(roster))
    by_id = {p["id"]: p for p in roster}
    team = {
        "bank": 0,
        "free_transfers": 1,
        "captain": WEAK_CAPTAIN,
        "vice_captain": OWNED_IDS[2],
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    (data_dir / "team.json").write_text(json.dumps(team))


def app_for(data_dir: Path, account: FakeAccount, *, dry_run: bool = False) -> TestClient:
    applier = PlanApplier(account, dry_run=dry_run)  # type: ignore[arg-type]
    return TestClient(
        create_app(
            data_dir,
            now=lambda: TEST_NOW,
            fetch_snapshot=lambda: SnapshotStore(data_dir).latest(),
            plan_applier=applier,
        ),
        base_url="http://localhost",
    )


@pytest.fixture
def account() -> FakeAccount:
    return FakeAccount(players())


@pytest.fixture
def client(tmp_path: Path, account: FakeAccount) -> TestClient:
    write_data(tmp_path, players())
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    return app_for(tmp_path, account)


def plan_id(client: TestClient) -> str:
    return str(client.get("/api/review").json()["plan"]["id"])


def latest_run(client: TestClient) -> dict:
    return client.get("/api/runs/latest").json()


def recommend_chip(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    advice = ChipAdvice(name, name.title(), "play", GW, "test recommendation", 1.0, GW, GW)
    report = ChipReport((), (advice,), advice, ())
    monkeypatch.setattr("fpl_agent.review.service.advise", lambda *_a, **_k: report)


# ---- Approval -------------------------------------------------------------------------------


def test_approval_records_the_plan_revision_and_writes_nothing(client, account, tmp_path):
    pid = plan_id(client)

    response = client.post(f"/api/plans/{pid}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["plan_id"] == pid and body["phase"] == "approved" and body["chip"] is None
    assert body["changes"]["captain"]["id"] != WEAK_CAPTAIN
    assert len(body["changes"]["xi"]) == 11 and len(body["changes"]["bench"]) == 4
    assert account.saved == [] and account.reads == 0
    assert latest_run(client)["approved"] is True
    log = [json.loads(x) for x in (tmp_path / "approvals.jsonl").read_text().splitlines()]
    assert log[0]["plan_id"] == pid
    assert client.get("/api/apply").json()["phase"] == "approved"


def test_approval_needs_a_completed_run(tmp_path, account):
    write_data(tmp_path, players())
    client = app_for(tmp_path, account)

    response = client.post(f"/api/plans/{plan_id(client)}/approve")

    assert response.status_code == 409
    assert account.saved == []


def test_a_chip_is_approved_only_with_its_own_confirmation(client, monkeypatch):
    recommend_chip(monkeypatch, "bboost")
    client.app.state.review.invalidate()  # type: ignore[attr-defined]
    plan = client.get("/api/review").json()["plan"]
    assert plan["chip"] == "bboost"

    unconfirmed = client.post(f"/api/plans/{plan['id']}/approve")
    confirmed = client.post(f"/api/plans/{plan['id']}/approve", json={"play_chip": True})

    assert unconfirmed.status_code == 422 and "decline" in unconfirmed.json()["detail"]
    assert confirmed.status_code == 200 and confirmed.json()["chip"]["name"] == "bboost"


def test_declining_a_chip_recalculates_a_no_chip_plan_before_approval(client, monkeypatch):
    recommend_chip(monkeypatch, "bboost")
    client.app.state.review.invalidate()  # type: ignore[attr-defined]
    plan = client.get("/api/review").json()["plan"]

    declined = client.post(f"/api/plans/{plan['id']}/edit", json={"chip": None}).json()
    response = client.post(f"/api/plans/{declined['id']}/approve")

    assert declined["chip"] is None and declined["id"] != plan["id"]
    assert declined["chip_comparison"] is None
    assert response.status_code == 200 and response.json()["chip"] is None


# ---- Apply ----------------------------------------------------------------------------------


def test_apply_needs_its_own_explicit_confirmation(client, account):
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")

    missing = client.post("/api/apply/confirm", json={"plan_id": pid})

    assert missing.status_code == 422 and account.saved == []


def test_confirmed_apply_writes_then_completes_on_a_matching_read_back(client, account, tmp_path):
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")

    body = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True}).json()

    assert body["phase"] == "verified" and body["outcome"]["status"] == "matched"
    assert len(account.saved) == 1
    assert latest_run(client)["apply_outcome"]["phase"] == "verified"
    event = json.loads((tmp_path / "apply-events.jsonl").read_text().splitlines()[-1])
    assert event["success"] is True and event["plan_id"] == pid
    again = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    assert again.status_code == 409 and len(account.saved) == 1


def test_dry_run_never_writes_and_keeps_the_manual_path(tmp_path, account):
    write_data(tmp_path, players())
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = app_for(tmp_path, account, dry_run=True)
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")

    response = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})

    assert response.status_code == 409 and "Dry run" in response.json()["detail"]
    assert account.saved == []
    assert client.get("/api/apply").json()["phase"] == "approved"


def test_a_plan_edit_after_approval_withdraws_it_and_a_stale_revision_cannot_apply(client, account):
    first = client.get("/api/review").json()["plan"]
    client.post(f"/api/plans/{first['id']}/approve")
    other = next(p for p in first["xi"] if p["id"] != first["captain"]["id"])

    edited = client.post(f"/api/plans/{first['id']}/edit", json={"captain": other["id"]}).json()
    stale = client.post("/api/apply/confirm", json={"plan_id": first["id"], "confirm": True})

    assert edited["id"] != first["id"]
    assert stale.status_code == 409 and account.saved == []
    assert client.get("/api/apply").status_code == 404
    assert latest_run(client)["approved"] is False
    assert client.post(f"/api/plans/{edited['id']}/approve").status_code == 200


def test_an_upstream_change_after_approval_needs_fresh_approval(client, account, tmp_path):
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")
    flagged = [dict(p, status="i") if p["id"] == OWNED_IDS[0] else p for p in players()]
    SnapshotStore(tmp_path).save(snapshot(flagged))

    response = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})

    assert response.status_code == 409 and response.json()["detail"]["reasons"]
    assert account.saved == []
    assert client.get("/api/apply").status_code == 404  # the Approval was withdrawn


def test_a_new_plan_after_apply_never_changes_the_applied_team_on_its_own(client, account):
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")
    client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    applied = json.loads(json.dumps(account.doc))
    plan = client.get("/api/review").json()["plan"]
    other = next(p for p in plan["xi"] if p["id"] != plan["captain"]["id"])

    client.post(f"/api/plans/{pid}/edit", json={"captain": other["id"]})

    assert account.doc == applied and len(account.saved) == 1
    assert client.get("/api/apply").status_code == 404


# ---- Manual fallback and read-back ------------------------------------------------------------


def test_the_manual_checklist_persists_and_completes_only_on_a_matching_read_back(
    tmp_path, account
):
    write_data(tmp_path, players())
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = app_for(tmp_path, account, dry_run=True)
    pid = plan_id(client)
    approved = client.post(f"/api/plans/{pid}/approve").json()
    steps = [step["n"] for step in approved["checklist"]["steps"]]
    assert approved["checklist"]["fpl_url"].startswith("https://fantasy.premierleague.com/")

    client.put("/api/apply/checklist", json={"plan_id": pid, "done": steps[:2]})
    restarted = app_for(tmp_path, account, dry_run=True)
    assert restarted.get("/api/apply").json()["checklist"]["done"] == steps[:2]

    not_yet = restarted.post("/api/apply/check", json={"plan_id": pid}).json()
    assert not_yet["phase"] == "incomplete" and not_yet["outcome"]["differences"]
    # The owner makes the changes by hand on FPL.
    account.save_picks(789, _expected_picks(approved))
    account.saved.clear()
    done = restarted.post("/api/apply/check", json={"plan_id": pid}).json()

    assert done["phase"] == "verified" and account.saved == []


def _expected_picks(view: dict) -> dict:
    changes = view["changes"]
    order = [p["id"] for p in changes["xi"] + changes["bench"]]
    return {
        "chip": None,
        "picks": [
            {
                "element": pid,
                "position": position,
                "is_captain": pid == changes["captain"]["id"],
                "is_vice_captain": pid == changes["vice_captain"]["id"],
            }
            for position, pid in enumerate(order, start=1)
        ],
    }


def test_an_apply_left_incomplete_with_an_active_wildcard_verifies_on_check_after_a_restart(
    client, account, tmp_path, monkeypatch
):
    recommend_chip(monkeypatch, "wildcard")
    client.app.state.review.invalidate()  # type: ignore[attr-defined]
    pid = client.get("/api/review").json()["plan"]["id"]
    approved = client.post(f"/api/plans/{pid}/approve", json={"play_chip": True}).json()
    assert approved["chip"]["name"] == "wildcard"
    expected = _expected_picks(approved)["picks"]
    prices = {p["id"]: p["now_cost"] for p in players()}
    # The owner played the Wildcard and made the transfers by hand; captains are still to set.
    account.doc["chips"] = [
        {"name": "wildcard", "status_for_entry": "active", "played_by_entry": [GW],
         "chip_type": "transfer", "is_pending": False},
        {"name": "freehit", "status_for_entry": "played", "played_by_entry": [GW - 3],
         "chip_type": "transfer", "is_pending": False},
    ]  # fmt: skip
    account.doc["picks"] = [
        {**p, "selling_price": prices[p["element"]], "is_captain": False, "is_vice_captain": False}
        for p in expected
    ]
    account.save_error = ApplyError("FPL picks save failed (HTTP 400)")
    failed = client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True}).json()
    assert failed["phase"] == "incomplete"
    assert [payload["chip"] for payload in account.saved] == [None]
    assert not any("Wildcard" in d for d in failed["outcome"]["differences"])
    # The owner set the captains by hand; the app restarts.
    account.save_error = None
    account.doc["picks"] = [{**p, "selling_price": prices[p["element"]]} for p in expected]
    restarted = app_for(tmp_path, account)
    assert restarted.get("/api/apply").json()["phase"] == "incomplete"

    checked = restarted.post("/api/apply/check", json={"plan_id": pid}).json()

    assert checked["phase"] == "verified" and checked["outcome"]["differences"] == []
    assert len(account.saved) == 1  # no new write, and no new Approval
    event = json.loads((tmp_path / "apply-events.jsonl").read_text().splitlines()[-1])
    assert event["success"] is True and event["plan_id"] == pid


# ---- Restart during a write -------------------------------------------------------------------


class Crash(BaseException):
    """The process stops while the write is in flight."""


def crash_during_write(client: TestClient, account: FakeAccount) -> str:
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")
    account.crash_on_save = Crash()
    with pytest.raises(Crash):
        client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    account.crash_on_save = None
    return pid


def test_restart_after_a_completed_write_reads_back_and_completes_without_another_write(
    client, account, tmp_path
):
    pid = crash_during_write(client, account)
    writes = len(account.saved)

    restarted = app_for(tmp_path, account)
    view = restarted.get("/api/apply").json()

    assert view["plan_id"] == pid and view["phase"] == "verified"
    assert len(account.saved) == writes == 1


def test_restart_after_a_partial_write_shows_differences_and_needs_a_fresh_confirmation(
    client, account, tmp_path
):
    pid = crash_during_write(client, account)
    # Only part of the write reached FPL: the captain is still the old one.
    for pick in account.doc["picks"]:
        pick["is_captain"] = pick["element"] == WEAK_CAPTAIN
    restarted = app_for(tmp_path, account)

    view = restarted.get("/api/apply").json()
    blind = restarted.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})

    assert view["phase"] == "incomplete"
    assert any("Captain" in d for d in view["outcome"]["differences"])
    assert blind.status_code == 409 and len(account.saved) == 1

    confirmed = restarted.post(
        "/api/apply/confirm",
        json={"plan_id": pid, "confirm": True, "check_id": view["outcome"]["check_id"]},
    ).json()
    assert confirmed["phase"] == "verified" and len(account.saved) == 2


def test_an_unavailable_read_back_leaves_apply_unverified_and_blocks_every_write(
    client, account, tmp_path
):
    pid = crash_during_write(client, account)
    account.read_error = ApplyError("FPL team read failed (ConnectTimeout)")
    restarted = app_for(tmp_path, account)

    view = restarted.get("/api/apply").json()
    retry = restarted.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    other = next(p for p in view["changes"]["xi"] if p["id"] != view["changes"]["captain"]["id"])
    edit = restarted.post(f"/api/plans/{pid}/edit", json={"captain": other["id"]})
    new_run = restarted.post("/api/runs")

    assert view["phase"] == "before_write" and view["outcome"]["status"] == "unavailable"
    assert retry.status_code == 409 and edit.status_code == 409 and new_run.status_code == 409
    assert len(account.saved) == 1

    account.read_error = None
    resolved = restarted.post("/api/apply/check", json={"plan_id": pid}).json()
    assert resolved["phase"] == "verified" and len(account.saved) == 1


@pytest.mark.usefixtures("accepted_target")
def test_unverified_transfers_stay_manual_and_send_nothing(tmp_path, account):
    star = player(99, 3, 4, ppg=9.0)
    write_data(tmp_path, players(star))
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = app_for(tmp_path, account)
    plan = client.get("/api/review").json()["plan"]
    assert plan["transfers"]
    client.post(f"/api/plans/{plan['id']}/approve")

    body = client.post("/api/apply/confirm", json={"plan_id": plan["id"], "confirm": True}).json()

    assert body["phase"] == "incomplete" and "by hand" in body["outcome"]["message"]
    assert any("Transfer out" in d for d in body["outcome"]["differences"])
    assert account.saved == []


def test_approving_again_keeps_a_started_apply_and_its_differences(client, account):
    pid = crash_during_write(client, account)
    for pick in account.doc["picks"]:
        pick["is_captain"] = pick["element"] == WEAK_CAPTAIN
    restarted = app_for(client.app.state.data_dir, account)  # type: ignore[attr-defined]
    seen = restarted.get("/api/apply").json()

    again = restarted.post(f"/api/plans/{pid}/approve").json()
    blind = restarted.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})

    assert again["phase"] == "incomplete"
    assert again["outcome"]["check_id"] == seen["outcome"]["check_id"]
    assert blind.status_code == 409 and len(account.saved) == 1


def test_a_restart_reads_fpl_back_again_even_after_an_unavailable_read_back(
    client, account, tmp_path
):
    crash_during_write(client, account)
    account.read_error = ApplyError("FPL team read failed (ConnectTimeout)")
    assert app_for(tmp_path, account).get("/api/apply").json()["phase"] == "before_write"
    account.read_error = None

    view = app_for(tmp_path, account).get("/api/apply").json()

    assert view["phase"] == "verified" and len(account.saved) == 1


class TransferWriter:
    """FPL's transfer request, as the fake account sees it."""

    def __init__(self, account: FakeAccount) -> None:
        self.account = account
        self.calls = 0
        self.transfers: list[dict] = []

    def write(self, entry_id, plan, team) -> None:
        self.calls += 1
        self.transfers.extend(transfer_payload(entry_id, plan, team)["transfers"])
        swaps = {t.out_id: t.in_id for t in plan.transfers}
        for pick in self.account.doc["picks"]:
            pick["element"] = swaps.get(pick["element"], pick["element"])


@pytest.fixture
def priced_apply(tmp_path, routes, transport, clock):
    """A draft prices one transfer at £6.4m funded by a £6.5m sale, with a warm FPL cache."""
    roster = players(player(99, 3, 4, ppg=9.0, cost=64))
    write_data(tmp_path, roster)
    snap = snapshot(roster)
    finish_run(tmp_path, snap, lambda: TEST_NOW)
    routes.update({f"/api{path}": response.body for path, response in snap.responses.items()})
    public = FplClient(
        transport=transport,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        wall_clock=lambda: TEST_NOW,
    )
    source = live_snapshot(public, now=lambda: TEST_NOW)
    account = FakeAccount(roster)
    writer = TransferWriter(account)

    def open_app():
        return TestClient(
            create_app(
                tmp_path,
                now=lambda: TEST_NOW,
                fetch_snapshot=source,
                account_reader=account,
                plan_applier=PlanApplier(
                    account,
                    dry_run=False,
                    transfers_write_verified=True,
                    transfer_writer=writer,
                ),
            ),
            base_url="http://localhost",
        )

    client = open_app()
    plan = (
        client.post(f"/api/plans/{plan_id(client)}/edit", json={"transfer": {"out": 87, "in": 99}})
        .raise_for_status()
        .json()
    )
    assert plan["bank_after"] == 1
    approved = client.post(
        f"/api/plans/{plan['id']}/approve", json={"play_chip": bool(plan["chip"])}
    )
    assert approved.status_code == 200, approved.text
    return client, plan, account, writer, public, open_app


def test_live_price_rise_blocks_every_write_and_keeps_the_repriced_plan(
    priced_apply, routes, tmp_path
):
    client, plan, account, writer, public, open_app = priced_apply
    for item in routes["/api/bootstrap-static/"]["elements"]:
        if item["id"] == 99:
            item["now_cost"] = 66
    next(p for p in account.doc["picks"] if p["element"] == 87)["selling_price"] = 64
    cached = public.get("/bootstrap-static/").body["elements"]
    assert next(p for p in cached if p["id"] == 99)["now_cost"] == 64

    response = client.post("/api/apply/confirm", json={"plan_id": plan["id"], "confirm": True})

    assert response.status_code == 409
    assert writer.calls == 0 and account.saved == []
    assert not (tmp_path / "apply-events.jsonl").exists()
    assert response.json()["detail"]["code"] == "over_budget"
    assert client.get("/api/apply").status_code == 404
    restarted = open_app()
    reopened = restarted.get("/api/review").raise_for_status().json()
    assert reopened["prices_as_of"] == TEST_NOW.isoformat()
    saved = reopened["plan"]
    assert saved["bank_after"] == -2
    (transfer,) = saved["transfers"]
    assert (transfer["out"]["id"], transfer["out"]["price"]) == (87, 64)
    assert (transfer["in"]["id"], transfer["in"]["price"]) == (99, 66)
    for key in ("xi", "bench"):
        assert [p["id"] for p in saved[key]] == [p["id"] for p in plan[key]]
    assert saved["captain"]["id"] == plan["captain"]["id"]
    assert saved["edited_by_owner"] is True
    blocked = restarted.post(f"/api/plans/{saved['id']}/approve")
    assert blocked.status_code == 422 and "£0.2m over budget" in blocked.json()["detail"]


@pytest.mark.parametrize("buy_price, bank_after", [(65, 1), (66, 0)])
def test_live_price_rise_still_applies_if_the_plan_fits(
    priced_apply, routes, buy_price, bank_after
):
    client, plan, account, writer, _, _ = priced_apply
    for item in routes["/api/bootstrap-static/"]["elements"]:
        if item["id"] == 99:
            item["now_cost"] = buy_price
        elif item["id"] == 87:
            item["now_cost"] = 68  # only the live £6.6m Selling price funds the transfer
    next(p for p in account.doc["picks"] if p["element"] == 87)["selling_price"] = 66
    save_picks = account.save_picks

    def save_after_transfer(team_id, payload):
        account.doc["transfers"]["bank"] = bank_after  # the Bank reported by FPL after the trade
        save_picks(team_id, payload)

    account.save_picks = save_after_transfer

    response = client.post("/api/apply/confirm", json={"plan_id": plan["id"], "confirm": True})

    assert response.status_code == 200, response.text
    assert response.json()["phase"] == "verified"
    assert response.json()["changes"]["bank_after"] == bank_after
    assert writer.transfers == [
        {"element_in": 99, "element_out": 87, "purchase_price": buy_price, "selling_price": 66}
    ]
    assert len(account.saved) == 1


@pytest.mark.usefixtures("accepted_target")
def test_restart_after_transfers_but_before_the_lineup_writes_only_what_remains(tmp_path, account):
    star = player(99, 3, 4, ppg=9.0)
    write_data(tmp_path, players(star))
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    writer = TransferWriter(account)

    def verified_app() -> TestClient:
        applier = PlanApplier(
            account,  # type: ignore[arg-type]
            dry_run=False,
            transfers_write_verified=True,
            transfer_writer=writer,
        )
        return TestClient(
            create_app(
                tmp_path,
                now=lambda: TEST_NOW,
                fetch_snapshot=lambda: SnapshotStore(tmp_path).latest(),
                plan_applier=applier,
            ),
            base_url="http://localhost",
        )

    client = verified_app()
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")
    original_save = account.save_picks

    def crash_before_picks(team_id, payload):  # the transfers went through, the lineup did not
        raise Crash()

    account.save_picks = crash_before_picks  # type: ignore[method-assign]
    with pytest.raises(Crash):
        client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True})
    account.save_picks = original_save  # type: ignore[method-assign]
    assert writer.calls == 1

    restarted = verified_app()
    view = restarted.get("/api/apply").json()
    assert view["phase"] == "incomplete" and view["valid"] is True
    assert not any("Transfer out" in d for d in view["outcome"]["differences"])

    done = restarted.post(
        "/api/apply/confirm",
        json={"plan_id": pid, "confirm": True, "check_id": view["outcome"]["check_id"]},
    ).json()

    assert done["phase"] == "verified"
    assert writer.calls == 1 and len(account.saved) == 1


def paused_progress(client: TestClient) -> dict:
    [progress] = client.get("/api/workflow/progress").json()
    paused = [
        n for n in client.get("/api/workflow/notifications").json() if n["kind"] == "run_paused"
    ]
    assert [n["pause"] for n in paused] == [progress["pause"]]
    assert (progress["stage"], progress["status"]) == ("Apply", "waiting")
    assert progress["percent"] is None
    return progress


def test_an_interrupted_apply_is_paused_and_asks_for_a_read_back(client, account):
    crash_during_write(client, account)

    pause = paused_progress(client)["pause"]

    assert pause["reason"] == "Apply stopped before FPL was read back."
    assert pause["steps"] == [
        "Press Check FPL in Apply. Nothing is written again until FPL is read back."
    ]
    assert pause["action"] == {"label": "Go to Apply", "stage": "apply"}


@pytest.mark.parametrize(
    "error, first_step",
    [
        (
            "FPL sign-in expired; run `make fpl-login`",
            "Run `make fpl-login` in your FPL-Agent folder.",
        ),
        ("FPL did not answer", "Check that the FPL website is up."),
    ],
)
def test_an_apply_that_cannot_read_fpl_back_says_how_to_unblock_it(
    client, account, error, first_step
):
    pid = crash_during_write(client, account)
    account.read_error = ApplyError(error)
    client.post("/api/apply/check", json={"plan_id": pid})

    steps = paused_progress(client)["pause"]["steps"]

    assert steps[0] == first_step
    assert any(step.startswith("Press Check FPL") for step in steps)


def test_an_apply_that_is_still_writing_is_not_shown_as_paused(client, account, monkeypatch):
    seen = {}
    save = account.save_picks

    def watch(team_id, payload):
        [seen["progress"]] = client.get("/api/workflow/progress").json()
        seen["kinds"] = [n["kind"] for n in client.get("/api/workflow/notifications").json()]
        save(team_id, payload)

    monkeypatch.setattr(account, "save_picks", watch)
    pid = plan_id(client)
    client.post(f"/api/plans/{pid}/approve")
    client.post("/api/apply/confirm", json={"plan_id": pid, "confirm": True}).raise_for_status()

    assert (seen["progress"]["stage"], seen["progress"]["status"]) == ("Apply", "running")
    assert seen["progress"]["pause"] is None
    assert "run_paused" not in seen["kinds"]
