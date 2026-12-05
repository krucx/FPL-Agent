import json
import multiprocessing
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from fpl_agent.applier import (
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


def test_plan_apply_saves_picks_then_reads_back_and_confirms_match():
    team_doc = {
        "picks": [
            {
                "element": player,
                "position": pos,
                "selling_price": 50,
                "is_captain": player == 1,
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

    assert outcome.success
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


def test_unverified_transfer_path_writes_only_picks_and_keeps_transfers_manual():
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

    assert not outcome.success
    assert "read-back" in outcome.message
    assert not writer.called and reader.picks_saved
