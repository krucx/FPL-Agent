import json
import multiprocessing
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from fpl_agent.applier import (
    ApplyError,
    AuthSession,
    FplAccountReader,
    InvalidGrant,
    PlanApplier,
    SecretFileTokenStore,
    SignedInTeam,
    cross_check_used_chips,
    default_token_store,
    import_clipboard_token,
    oidc_credentials_from_clipboard,
    run_fpl_login,
    team_differences,
    transfer_payload,
    used_chips_from_my_team,
)
from fpl_agent.plan import OwnedPlayer, Plan, Team, Transfer


class MemoryTokenStore:
    def __init__(self, token: str = "old-token") -> None:
        self.token = token

    def get(self) -> str:
        return self.token

    def set(self, token: str) -> None:
        self.token = token


def test_secret_file_token_store_reads_and_rotates_without_logging(tmp_path, capsys):
    path = tmp_path / "fpl-token"
    store = SecretFileTokenStore(path)
    store.set("rotated-private-token")
    assert store.get() == "rotated-private-token"
    assert path.stat().st_mode & 0o777 == 0o600
    assert "rotated-private-token" not in capsys.readouterr().out


def test_token_store_uses_external_file_only_when_configured(tmp_path, monkeypatch):
    token_file = tmp_path / "external" / "fpl-token"
    token_file.parent.mkdir()
    monkeypatch.setenv("FPL_CREDENTIAL_FILE", str(token_file))

    store = default_token_store()
    store.set("fpl-refresh-token")

    assert isinstance(store, SecretFileTokenStore)
    assert token_file.read_text() == "fpl-refresh-token"


def test_fpl_login_waits_for_enter_retries_invalid_clipboard_and_succeeds(monkeypatch, capsys):
    clipboard = iter(["make fpl-login", '{"refresh_token":"secret"}'])
    prompts = []
    store = MemoryTokenStore()

    def fake_pbpaste(*args, **kwargs):
        return type("Result", (), {"stdout": next(clipboard)})()

    monkeypatch.setattr("fpl_agent.applier.subprocess.run", fake_pbpaste)
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "")
    monkeypatch.setattr("fpl_agent.applier.login_token_store", lambda: store)
    monkeypatch.setattr("fpl_agent.applier.remove_legacy_keychain_item", lambda: False)
    monkeypatch.setattr("fpl_agent.applier.import_clipboard_token", lambda **kw: kw["clipboard"]())

    assert run_fpl_login() == 0
    out = capsys.readouterr()
    assert "Copy the value in DevTools, then press Enter here" in prompts[0]
    assert (
        "Clipboard doesn't contain the oidc.user value. Run the DevTools line, then press Enter"
        in out.err
    )


def test_fpl_login_reports_safe_step_and_error_without_secrets(monkeypatch, capsys):
    monkeypatch.setattr(
        "fpl_agent.applier.subprocess.run",
        lambda *a, **k: type("Result", (), {"stdout": '{"refresh_token":"secret"}'})(),
    )
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr("fpl_agent.applier.login_token_store", MemoryTokenStore)

    def fail_parse(**kwargs):
        raise ValueError("safe detail")

    monkeypatch.setattr("fpl_agent.applier.import_clipboard_token", fail_parse)

    assert run_fpl_login() == 1
    err = capsys.readouterr().err
    assert "parse" in err and "safe detail" in err
    assert "secret" not in err


def test_oidc_credentials_are_extracted_from_the_clipboard_json():
    clipboard = (
        "oidc.user:https://account.premierleague.com/as:client-123 "
        '{"refresh_token":"rotate-me","client_id":"json-client"}'
    )

    assert oidc_credentials_from_clipboard(clipboard) == ("rotate-me", "client-123")


def test_oidc_credentials_accept_client_id_from_json_when_clipboard_has_no_key():
    assert oidc_credentials_from_clipboard(
        '{"refresh_token":"rotate-me","client_id":"json-client"}'
    ) == ("rotate-me", "json-client")


def test_clipboard_import_exchanges_full_json_and_saves_rotated_token():
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})

    store = MemoryTokenStore()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        import_clipboard_token(
            clipboard=lambda: '{"refresh_token":"copied","client_id":"web-client"}',
            store=store,
            authority="https://issuer.test",
            http=http,
        )

    assert store.token == "rotated"
    assert b"client_id=web-client" in requests[1].content
    assert b"refresh_token=copied" in requests[1].content


def test_refresh_uses_discovery_and_persists_rotated_token_before_returning_access():
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})

    store = MemoryTokenStore()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        token = AuthSession(
            store, authority="https://issuer.test", client_id="client", http=http
        ).access_token()

    assert token == "access"
    assert store.token == "rotated"
    assert requests[1].url == "https://issuer.test/token"
    assert requests[1].content == (
        b"grant_type=refresh_token&client_id=client&refresh_token=old-token"
    )


def test_concurrent_private_calls_share_one_access_token_exchange():
    exchanges = []
    lock = threading.Lock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        with lock:
            exchanges.append(request.content)
        time.sleep(0.03)
        return httpx.Response(
            200,
            json={"access_token": "shared-access", "refresh_token": "rotated", "expires_in": 3600},
        )

    store = MemoryTokenStore()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        sessions = [
            AuthSession(store, authority="https://issuer.test", client_id="client", http=http)
            for _ in range(12)
        ]
        with ThreadPoolExecutor(max_workers=len(sessions)) as pool:
            tokens = list(pool.map(lambda session: session.access_token(), sessions))

    assert tokens == ["shared-access"] * len(sessions)
    assert len(exchanges) == 1


def test_cached_access_token_is_reused_until_safety_margin(tmp_path, monkeypatch):
    import fpl_agent.applier as applier

    now = [100.0]
    monkeypatch.setattr(applier.time, "time", lambda: now[0])
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(
            200,
            json={
                "access_token": f"access-{len(requests)}",
                "refresh_token": "rotated",
                "expires_in": 600,
            },
        )

    store = MemoryTokenStore()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        session = AuthSession(
            store, authority="https://issuer.test", http=http, lock_path=tmp_path / "token.lock"
        )
        first = session.access_token()
        assert session.access_token() == first
        assert len(requests) == 2
        now[0] += 541
        assert session.access_token() != first
    assert requests.count("/token") == 2


def test_transient_token_endpoint_failure_is_not_classified_as_expired(tmp_path):
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        session = AuthSession(
            MemoryTokenStore(),
            authority="https://issuer.test",
            http=http,
            lock_path=tmp_path / "token.lock",
        )
        with pytest.raises(Exception, match="FPL temporarily unreachable") as error:
            session.access_token()
        assert not isinstance(error.value, InvalidGrant)


def test_rotated_token_save_failure_surfaces_without_returning_access(tmp_path):
    class FailedSaveStore(MemoryTokenStore):
        def set(self, token):
            raise OSError("fake save failure")

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        session = AuthSession(
            FailedSaveStore(),
            authority="https://issuer.test",
            http=http,
            lock_path=tmp_path / "token.lock",
        )
        with pytest.raises(Exception, match="could not be saved to the credential file"):
            session.access_token()


def _process_exchange(store_path, lock_path, exchange_log, start):
    import fpl_agent.applier as applier

    class FileTokenStore:
        def get(self):
            return open(store_path).read()

        def set(self, token):
            with open(store_path, "w") as stream:
                stream.write(token)

    def respond(request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        from urllib.parse import parse_qs

        refresh = parse_qs(request.content.decode())["refresh_token"][0]
        with open(exchange_log, "a") as stream:
            stream.write(refresh + "\n")
        time.sleep(0.05)
        return httpx.Response(
            200,
            json={
                "access_token": "access",
                "refresh_token": "rotated-" + refresh,
                "expires_in": 1800,
            },
        )

    start.wait()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        applier.AuthSession(
            FileTokenStore(), authority="https://issuer.test", http=http, lock_path=lock_path
        ).access_token()


def test_two_processes_exchange_the_refresh_token_once_and_share_the_access_token(tmp_path):
    store = tmp_path / "refresh-token"
    store.write_text("original")
    log = tmp_path / "exchanges"
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(2)
    workers = [
        ctx.Process(
            target=_process_exchange,
            args=(str(store), str(tmp_path / "token.lock"), str(log), start),
        )
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(10)
        assert worker.exitcode == 0
    used = log.read_text().splitlines()
    # The second process reuses the access token the first published instead of rotating again.
    assert used == ["original"]


def test_invalid_grant_tells_owner_to_rerun_login():
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        return httpx.Response(400, json={"error": "invalid_grant"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        session = AuthSession(MemoryTokenStore(), authority="https://issuer.test", http=http)
        with pytest.raises(InvalidGrant, match="run `make fpl-login`"):
            session.access_token()


def test_signed_in_account_entry_drives_my_team_read_and_used_chips():
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})
        if request.url.path == "/api/me/":
            return httpx.Response(200, json={"player": {"entry": 789}})
        return httpx.Response(
            200,
            json={
                "chips": [
                    {
                        "name": "wildcard",
                        "status_for_entry": "played",
                        "played_by_entry": [5],
                    },
                    {"name": "bboost", "status_for_entry": "available", "played_by_entry": []},
                ]
            },
        )

    store = MemoryTokenStore()
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        team = FplAccountReader(
            store,
            authority="https://issuer.test",
            client_id="client",
            base_url="https://fpl.test/api",
            http=http,
        ).my_team()

    assert team.entry_id == 789
    assert paths[-2:] == ["/api/me/", "/api/my-team/789/"]
    assert [(chip.name, chip.event) for chip in used_chips_from_my_team(team)] == [("wildcard", 5)]


def test_signed_in_chip_history_accepts_the_legacy_event_shape():
    team = SignedInTeam(
        789,
        {
            "chips": [
                {"name": "wildcard", "status_for_entry": "played", "event": 5},
                {"name": "bboost", "status_for_entry": "available", "event": None},
            ]
        },
    )

    assert [(chip.name, chip.event) for chip in used_chips_from_my_team(team)] == [("wildcard", 5)]


def test_signed_in_chip_history_is_cross_checked_when_manager_history_is_available():
    team = SignedInTeam(
        789,
        {"chips": [{"name": "wildcard", "status_for_entry": "played", "played_by_entry": [5]}]},
    )

    confirmed = cross_check_used_chips(team, [{"name": "wildcard", "event": 5}])
    assert [(chip.name, chip.event) for chip in confirmed] == [("wildcard", 5)]
    assert cross_check_used_chips(team, [{"name": "wildcard", "event": 6}]) is None


def test_signed_in_chip_history_without_a_gameweek_is_unavailable():
    team = SignedInTeam(789, {"chips": [{"name": "wildcard", "status_for_entry": "played"}]})

    assert cross_check_used_chips(team, None) is None


def test_signed_in_my_team_supplies_bank_selling_prices_and_captain():
    team = SignedInTeam(
        789,
        {
            "picks": [
                {"element": 17, "selling_price": 62, "is_captain": True},
                {"element": 18, "selling_price": 51, "is_vice_captain": True},
            ],
            "transfers": {"bank": 8, "limit": 2},
        },
    )

    current, captain, vice = team.as_review_team()

    assert [(player.player_id, player.selling_price) for player in current.players] == [
        (17, 62),
        (18, 51),
    ]
    assert (current.bank, current.free_transfers, captain, vice) == (8, 2, 17, 18)


def test_signed_in_my_team_supplies_the_transfer_state_for_the_no_transfer_baseline():
    team = SignedInTeam(
        789,
        {"picks": [], "transfers": {"bank": 8, "limit": 1, "made": 2, "cost": 4}},
    )

    current = team.as_review_team()[0]

    assert (current.free_transfers, current.transfers_made, current.hit_points_per_transfer) == (
        1,
        2,
        4,
    )


def test_plan_apply_saves_picks_then_reads_back_and_confirms_match():
    team_doc = {
        "picks": [
            {
                "element": player,
                "position": pos,
                "selling_price": 50,
                "is_captain": player == 3,
                "is_vice_captain": player == 2,
            }
            for pos, player in enumerate(range(1, 16), start=1)
        ],
        "transfers": {"bank": 8, "value": 1000, "limit": 2},
        "chips": [],
    }
    writes: list[object] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})
        if request.method == "GET" and request.url.path == "/api/me/":
            return httpx.Response(200, json={"player": {"entry": 789}})
        if request.method == "GET":
            return httpx.Response(200, json=team_doc)
        writes.append(json.loads(request.read()))
        team_doc["picks"] = [
            {**pick, "selling_price": 50}
            for pick in writes[-1]["picks"]  # FPL saved them
        ]
        return httpx.Response(202, json={})

    plan = Plan(
        gameweek=15,
        horizon=5,
        transfers=(),
        starting_xi=tuple(range(1, 12)),
        bench=(12, 13, 14, 15),
        captain=1,
        vice_captain=2,
        hits=0,
        hit_cost=0,
        free_transfers_used=0,
        free_transfers_next=3,
        banking="roll",
        bank_after=8,
        projected_points=10,
        keep_points=10,
        net_gain=0,
        warnings=(),
        names={i: str(i) for i in range(1, 16)},
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        applier = PlanApplier(
            FplAccountReader(MemoryTokenStore(), authority="https://issuer.test", http=http),
            dry_run=False,
        )
        outcome = applier.apply(
            plan,
            team=Team(tuple(OwnedPlayer(i, 50) for i in range(1, 16)), 8, 2),
        )

    assert outcome.success and outcome.sent and outcome.readback == "matched"
    assert writes == [
        {
            "chip": None,
            "picks": [
                {
                    "element": player,
                    "position": position,
                    "is_captain": player == 1,
                    "is_vice_captain": player == 2,
                }
                for position, player in enumerate(range(1, 16), start=1)
            ],
        }
    ]


def test_transfer_payload_uses_spike_prices_and_separate_endpoint_shape():
    plan = Plan(
        gameweek=15,
        horizon=5,
        transfers=(Transfer(3, "out", 56, 18, "in", 61, 2),),
        starting_xi=tuple(range(1, 12)),
        bench=(12, 13, 14, 18),
        captain=1,
        vice_captain=2,
        hits=0,
        hit_cost=0,
        free_transfers_used=1,
        free_transfers_next=1,
        banking="use",
        bank_after=3,
        projected_points=10,
        keep_points=10,
        net_gain=0,
        warnings=(),
        names={},
    )

    assert transfer_payload(789, plan, Team((OwnedPlayer(3, 56),), 0, 1)) == {
        "chip": None,
        "entry": 789,
        "event": 15,
        "transfers": [
            {
                "element_in": 18,
                "element_out": 3,
                "purchase_price": 61,
                "selling_price": 56,
            }
        ],
    }


def test_dry_run_does_not_read_or_write_private_fpl_endpoints():
    class NeverReadReader:
        def my_team(self, _team_id=None):
            raise AssertionError("dry-run called the signed-in reader")

        def save_picks(self, _team_id, _payload):
            raise AssertionError("dry-run attempted a write")

    outcome = PlanApplier(NeverReadReader()).apply(None, team=None)  # type: ignore[arg-type]

    assert not outcome.success
    assert not outcome.record_event
    assert "Dry run" in outcome.message


def test_unverified_transfers_send_nothing_until_they_are_made_by_hand():
    current = SignedInTeam(
        789,
        {
            "picks": [
                {
                    "element": player_id,
                    "position": position,
                    "selling_price": 50,
                    "is_captain": player_id == 1,
                    "is_vice_captain": player_id == 2,
                }
                for position, player_id in enumerate(range(1, 16), start=1)
            ],
            "transfers": {"bank": 8, "limit": 2},
        },
    )

    class FakeReader:
        def __init__(self) -> None:
            self.picks_saved = False

        def my_team(self, _team_id: int | None = None) -> SignedInTeam:
            return current

        def save_picks(self, _team_id: int, _payload: dict) -> None:
            self.picks_saved = True

    class FakeTransferWriter:
        called = False

        def write(self, _team_id: int, _plan: Plan, _team: Team) -> None:
            self.called = True

    plan = Plan(
        gameweek=15,
        horizon=5,
        transfers=(Transfer(3, "out", 50, 18, "in", 55, 1),),
        starting_xi=tuple(range(1, 12)),
        bench=(12, 13, 14, 18),
        captain=1,
        vice_captain=2,
        hits=0,
        hit_cost=0,
        free_transfers_used=1,
        free_transfers_next=1,
        banking="use",
        bank_after=3,
        projected_points=10,
        keep_points=10,
        net_gain=0,
        warnings=(),
        names={},
    )
    reader = FakeReader()
    writer = FakeTransferWriter()
    outcome = PlanApplier(
        reader,  # type: ignore[arg-type]
        dry_run=False,
        transfers_write_verified=False,
        transfer_writer=writer,
    ).apply(plan, team=Team(tuple(OwnedPlayer(i, 50) for i in range(1, 16)), 8, 2))

    assert not outcome.success and not outcome.sent
    assert "by hand" in outcome.message
    assert not writer.called and not reader.picks_saved


# ---- Apply writes only what remains, and reads FPL back -------------------------------------


def _picks(order: list[int], captain: int, vice: int) -> list[dict]:
    return [
        {
            "element": player_id,
            "position": position,
            "selling_price": 50,
            "is_captain": player_id == captain,
            "is_vice_captain": player_id == vice,
        }
        for position, player_id in enumerate(order, start=1)
    ]


def _plan(*, transfers=(), xi=tuple(range(1, 12)), bench=(12, 13, 14, 15), captain=1, vice=2):
    return Plan(
        gameweek=15,
        horizon=5,
        transfers=transfers,
        starting_xi=xi,
        bench=bench,
        captain=captain,
        vice_captain=vice,
        hits=0,
        hit_cost=0,
        free_transfers_used=len(transfers),
        free_transfers_next=1,
        banking="use" if transfers else "roll",
        bank_after=8,
        projected_points=10,
        keep_points=10,
        net_gain=0,
        warnings=(),
        names={i: f"Player{chr(64 + i)}" for i in range(1, 20)},
    )


class ScriptedReader:
    """A fake signed-in FPL account: reads return the current team; a picks save changes it."""

    def __init__(self, picks: list[dict], *, bank: int = 8, fail_reads_after_write=False) -> None:
        self.doc = {"picks": picks, "transfers": {"bank": bank, "limit": 1}, "chips": []}
        self.saved: list[dict] = []
        self.fail_reads_after_write = fail_reads_after_write

    def my_team(self, _team_id=None) -> SignedInTeam:
        if self.saved and self.fail_reads_after_write:
            raise ApplyError("FPL team read failed (ConnectTimeout)")
        return SignedInTeam(789, json.loads(json.dumps(self.doc)))

    def save_picks(self, _team_id, payload) -> None:
        self.saved.append(payload)
        self.doc["picks"] = [{**pick, "selling_price": 50} for pick in payload["picks"]]


STARTING = Team(tuple(OwnedPlayer(i, 50) for i in range(1, 16)), 8, 1)


def test_apply_sends_nothing_when_fpl_already_matches_the_plan():
    reader = ScriptedReader(_picks(list(range(1, 16)), 1, 2))

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING)  # type: ignore[arg-type]

    assert outcome.success and not outcome.sent and reader.saved == []
    assert outcome.readback == "matched"


def test_transfers_made_by_hand_leave_only_the_lineup_to_write():
    plan = _plan(
        transfers=(Transfer(15, "PlayerO", 50, 18, "PlayerR", 50, 1),), bench=(12, 13, 14, 18)
    )
    reader = ScriptedReader(_picks([*range(1, 15), 18], 3, 2))  # transfer made, captain not

    outcome = PlanApplier(reader, dry_run=False).apply(plan, team=STARTING)  # type: ignore[arg-type]

    assert outcome.success and outcome.sent and len(reader.saved) == 1


def test_a_team_changed_outside_the_plan_is_not_written():
    reader = ScriptedReader(_picks([*range(1, 15), 19], 1, 2))  # 19 was never in the Plan

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING)  # type: ignore[arg-type]

    assert not outcome.success and not outcome.sent and reader.saved == []
    assert "outside the approved Plan" in outcome.message


def test_unavailable_read_back_after_a_write_leaves_the_outcome_uncertain():
    reader = ScriptedReader(_picks(list(range(1, 16)), 3, 2), fail_reads_after_write=True)

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING)  # type: ignore[arg-type]

    assert not outcome.success and outcome.sent and outcome.readback == "unavailable"


def test_read_back_differences_name_exactly_what_is_left():
    plan = _plan(
        transfers=(Transfer(15, "PlayerO", 50, 18, "PlayerR", 50, 1),), bench=(12, 13, 14, 18)
    )
    team = SignedInTeam(789, {"picks": _picks(list(range(1, 16)), 3, 2), "transfers": {"bank": 8}})

    differences = team_differences(plan, team, chip="bboost")

    assert differences == [
        "Transfer out PlayerO and in PlayerR.",
        "Captain should be PlayerA (FPL has PlayerC).",
        "Play Bench Boost.",
    ]


# ---- Chips already played on FPL, and the lineup save -----------------------------------------

# The real my-team chip shape (fake IDs): the Plan's Gameweek is 15. FPL shows a chip played for
# the current Gameweek as "active" until the Deadline, and earlier ones as "played".
ACTIVE_WILDCARD = {
    "name": "wildcard",
    "status_for_entry": "active",
    "played_by_entry": [15],
    "chip_type": "transfer",
    "is_pending": False,
}
EARLIER_CHIPS = [
    {"name": "freehit", "status_for_entry": "played", "played_by_entry": [12],
     "chip_type": "transfer", "is_pending": False},
    {"name": "bboost", "status_for_entry": "played", "played_by_entry": [6],
     "chip_type": "team", "is_pending": False},
    {"name": "3xc", "status_for_entry": "played", "played_by_entry": [3],
     "chip_type": "team", "is_pending": False},
]  # fmt: skip
# GK 1 and 12; DEF 2-5 and 13; MID 6-9 and 14; FWD 10, 11 and 15.
ELEMENT_TYPES = {1: 1, 12: 1, 13: 2, 14: 3, 15: 4}
ELEMENT_TYPES |= {i: 2 for i in range(2, 6)} | {i: 3 for i in range(6, 10)} | {10: 4, 11: 4}


def _typed_picks(order: list[int], captain: int, vice: int) -> list[dict]:
    return [
        {**p, "element_type": ELEMENT_TYPES[p["element"]]} for p in _picks(order, captain, vice)
    ]


class ChipReader(ScriptedReader):
    """A fake FPL that, like FPL, groups the saved XI by position and keeps chip state."""

    def __init__(self, picks: list[dict], chips: list[dict]) -> None:
        super().__init__(picks)
        self.doc["chips"] = chips

    def save_picks(self, _team_id, payload) -> None:
        self.saved.append(payload)
        self.doc["picks"] = [
            {**pick, "selling_price": 50, "element_type": ELEMENT_TYPES[pick["element"]]}
            for pick in payload["picks"]
        ]
        if payload["chip"]:
            self.doc["chips"] = [c for c in self.doc["chips"] if c["name"] != payload["chip"]] + [
                {"name": payload["chip"], "status_for_entry": "active", "played_by_entry": [15]}
            ]


def _order(payload: dict) -> list[int]:
    picks = sorted(payload["picks"], key=lambda p: p["position"])
    assert [p["position"] for p in picks] == list(range(1, 16))
    return [p["element"] for p in picks]


def test_an_active_wildcard_counts_as_played_for_its_gameweek():
    picks = _typed_picks(list(range(1, 16)), 1, 2)
    chips = [*EARLIER_CHIPS, ACTIVE_WILDCARD]
    team = SignedInTeam(789, {"picks": picks, "transfers": {"bank": 8}, "chips": chips})

    assert team_differences(_plan(), team, chip="wildcard") == []


def test_an_active_wildcard_with_a_matching_team_sends_nothing_and_verifies():
    reader = ChipReader(_typed_picks(list(range(1, 16)), 1, 2), [*EARLIER_CHIPS, ACTIVE_WILDCARD])

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING, chip="wildcard")  # type: ignore[arg-type]

    assert outcome.success and not outcome.sent and outcome.readback == "matched"
    assert reader.saved == []


def test_an_active_wildcard_with_another_lineup_saves_it_once_without_the_chip():
    # The owner played the Wildcard and made the transfers; lineup, captains and bench differ.
    reader = ChipReader(
        _typed_picks([1, 2, 3, 4, 13, 6, 7, 8, 14, 10, 15, 12, 5, 9, 11], 7, 8),
        [*EARLIER_CHIPS, ACTIVE_WILDCARD],
    )

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING, chip="wildcard")  # type: ignore[arg-type]

    assert outcome.success and outcome.sent and outcome.readback == "matched", outcome
    assert len(reader.saved) == 1
    payload = reader.saved[0]
    assert payload["chip"] is None
    assert _order(payload) == list(range(1, 16))
    captain = [p["element"] for p in payload["picks"] if p["is_captain"]]
    vice = [p["element"] for p in payload["picks"] if p["is_vice_captain"]]
    assert (captain, vice) == ([1], [2])


def test_the_xi_is_saved_grouped_by_position_in_the_plans_order_within_each_group():
    plan = _plan(xi=(1, 2, 3, 4, 6, 7, 8, 10, 9, 11, 5), bench=(12, 14, 13, 15))
    reader = ChipReader(_typed_picks(list(range(1, 16)), 3, 2), [])

    PlanApplier(reader, dry_run=False).apply(plan, team=STARTING)  # type: ignore[arg-type]

    assert _order(reader.saved[0]) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 13, 15]
    assert plan.starting_xi == (1, 2, 3, 4, 6, 7, 8, 10, 9, 11, 5)  # the Plan is unchanged


def test_the_bench_goalkeeper_is_saved_twelfth():
    plan = _plan(bench=(13, 12, 14, 15))
    reader = ChipReader(_typed_picks(list(range(1, 16)), 3, 2), [])

    PlanApplier(reader, dry_run=False).apply(plan, team=STARTING)  # type: ignore[arg-type]

    assert _order(reader.saved[0])[11:] == [12, 13, 14, 15]


def test_a_wildcard_played_in_an_earlier_gameweek_does_not_count():
    earlier = {**ACTIVE_WILDCARD, "status_for_entry": "played", "played_by_entry": [4]}
    picks = _typed_picks(list(range(1, 16)), 1, 2)
    team = SignedInTeam(789, {"picks": picks, "transfers": {"bank": 8}, "chips": [earlier]})

    assert team_differences(_plan(), team, chip="wildcard") == [
        "Play Wildcard on FPL's transfers page."
    ]


def test_an_inactive_transfer_chip_is_never_sent_with_the_lineup():
    reader = ChipReader(_typed_picks(list(range(1, 16)), 3, 2), EARLIER_CHIPS[1:])

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING, chip="wildcard")  # type: ignore[arg-type]

    assert [p["chip"] for p in reader.saved] == [None]
    assert not outcome.success and outcome.sent
    assert outcome.differences == ("Play Wildcard on FPL's transfers page.",)
    assert "transfers page" in outcome.message


def test_an_inactive_transfer_chip_with_transfers_left_sends_nothing():
    plan = _plan(
        transfers=(Transfer(15, "PlayerO", 50, 18, "PlayerR", 50, 1),), bench=(12, 13, 14, 18)
    )
    reader = ChipReader(_picks(list(range(1, 16)), 1, 2), [])

    outcome = PlanApplier(reader, dry_run=False).apply(plan, team=STARTING, chip="freehit")  # type: ignore[arg-type]

    assert reader.saved == [] and not outcome.sent and not outcome.success


@pytest.mark.parametrize("active", [False, True])
def test_bench_boost_is_sent_with_the_lineup_whether_or_not_it_is_active(active):
    chips = [{"name": "bboost", "status_for_entry": "active", "played_by_entry": [15],
              "chip_type": "team", "is_pending": False}] if active else []  # fmt: skip
    reader = ChipReader(_typed_picks(list(range(1, 16)), 3, 2), chips)

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING, chip="bboost")  # type: ignore[arg-type]

    assert [p["chip"] for p in reader.saved] == ["bboost"]
    assert outcome.success and outcome.readback == "matched"


def test_an_active_bench_boost_with_a_matching_team_sends_nothing():
    chips = [{"name": "bboost", "status_for_entry": "active", "played_by_entry": [15]}]
    reader = ChipReader(_typed_picks(list(range(1, 16)), 1, 2), chips)

    outcome = PlanApplier(reader, dry_run=False).apply(_plan(), team=STARTING, chip="bboost")  # type: ignore[arg-type]

    assert outcome.success and reader.saved == []


def test_an_active_chip_is_used_and_public_history_without_it_still_agrees():
    team = SignedInTeam(789, {"chips": [*EARLIER_CHIPS, ACTIVE_WILDCARD]})
    earlier = [{"name": "freehit", "event": 12}, {"name": "bboost", "event": 6},
               {"name": "3xc", "event": 3}]  # fmt: skip

    expected = [("freehit", 12), ("bboost", 6), ("3xc", 3), ("wildcard", 15)]
    for history in (None, earlier, [*earlier, {"name": "wildcard", "event": 15}]):
        used = cross_check_used_chips(team, history)
        assert used is not None and sorted((c.name, c.event) for c in used) == sorted(expected)
    assert cross_check_used_chips(team, earlier[1:]) is None  # a played chip still disagrees


def test_a_refused_picks_save_reports_fpls_reason_without_the_token(caplog):
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": "https://issuer.test/token"})
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "secret-access", "refresh_token": "r"})
        return httpx.Response(400, json={"non_field_errors": ["Invalid " + "x" * 600]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        reader = FplAccountReader(MemoryTokenStore(), authority="https://issuer.test", http=http)
        with caplog.at_level("WARNING"), pytest.raises(ApplyError) as raised:
            reader.save_picks(789, {"chip": None, "picks": []})

    message = str(raised.value)
    assert message.startswith("FPL picks save failed (HTTP 400): ")
    assert "Invalid" in message and len(message) < 400
    assert "Invalid" in caplog.text
    assert "secret-access" not in message + caplog.text and "Bearer" not in caplog.text
