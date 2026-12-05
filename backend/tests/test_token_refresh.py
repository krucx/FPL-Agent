"""FPL rotates refresh tokens: a reused one is rejected and may revoke the whole session."""

import json
import multiprocessing
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs

import httpx
import pytest

import fpl_agent.applier as applier
from fpl_agent.applier import ApplyError, AuthSession, InvalidGrant, SecretFileTokenStore

ISSUER = "https://issuer.test"


class FakeIssuer:
    """Rotating issuer: each refresh token works once; reusing one is invalid_grant."""

    def __init__(self, valid: str = "t0", expires_in: int = 1800) -> None:
        self.valid = valid
        self.expires_in = expires_in
        self.used: list[str] = []
        self.count = 0
        self.guard = threading.Lock()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": f"{ISSUER}/token"})
        refresh = parse_qs(request.content.decode())["refresh_token"][0]
        with self.guard:
            self.used.append(refresh)
            if refresh != self.valid:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.count += 1
            self.valid = f"t{self.count}"
            return httpx.Response(
                200,
                json={
                    "access_token": f"access-{self.count}",
                    "refresh_token": self.valid,
                    "expires_in": self.expires_in,
                },
            )


class FileStore:
    def __init__(self, path) -> None:
        self.path = path

    def get(self) -> str:
        return self.path.read_text()

    def set(self, token: str) -> None:
        self.path.write_text(token)


def session(store, issuer, tmp_path, **kwargs):
    http = httpx.Client(transport=httpx.MockTransport(issuer))
    return AuthSession(
        store, authority=ISSUER, http=http, lock_path=tmp_path / "token.lock", **kwargs
    )


def test_many_threads_with_separate_stores_refresh_once_and_never_reuse_a_token(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer()

    def call(_):
        return session(FileStore(token_file), issuer, tmp_path).access_token()

    with ThreadPoolExecutor(max_workers=16) as pool:
        tokens = list(pool.map(call, range(16)))

    assert set(tokens) == {"access-1"}
    assert issuer.used == ["t0"]
    assert token_file.read_text() == "t1"


def _other_process(token_file, lock_dir, log, start):
    issuer = FakeIssuer(valid=open(token_file).read())

    def respond(request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": f"{ISSUER}/token"})
        refresh = parse_qs(request.content.decode())["refresh_token"][0]
        with open(log, "a") as stream:
            stream.write(refresh + "\n")
        time.sleep(0.05)
        return issuer(request)

    start.wait()
    from pathlib import Path

    store = FileStore(Path(token_file))
    http = httpx.Client(transport=httpx.MockTransport(respond))
    AuthSession(
        store, authority=ISSUER, http=http, lock_path=Path(lock_dir) / "token.lock"
    ).access_token()


def test_a_second_process_reuses_the_shared_access_token_instead_of_rotating(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    log = tmp_path / "exchanges"
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(3)
    workers = [
        ctx.Process(target=_other_process, args=(str(token_file), str(tmp_path), str(log), start))
        for _ in range(3)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(15)
        assert worker.exitcode == 0
    assert log.read_text().splitlines() == ["t0"]


def test_expired_memory_cache_reuses_a_valid_shared_access_token(tmp_path, monkeypatch):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer()
    first = session(FileStore(token_file), issuer, tmp_path).access_token()
    monkeypatch.setattr(applier, "_access_token_cache", {})  # a fresh process

    again = session(FileStore(token_file), issuer, tmp_path).access_token()

    assert again == first
    assert issuer.used == ["t0"]


def test_shared_access_token_is_not_reused_after_it_expires(tmp_path, monkeypatch):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer(expires_in=600)
    now = [1000.0]
    monkeypatch.setattr(applier.time, "time", lambda: now[0])
    monkeypatch.setattr(applier.time, "monotonic", lambda: now[0])
    first = session(FileStore(token_file), issuer, tmp_path).access_token()
    monkeypatch.setattr(applier, "_access_token_cache", {})
    now[0] += 541

    second = session(FileStore(token_file), issuer, tmp_path).access_token()

    assert second != first
    assert issuer.used == ["t0", "t1"]


def test_shared_access_token_file_is_private_and_scoped_to_the_store(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer()
    session(FileStore(token_file), issuer, tmp_path).access_token()
    state = [p for p in tmp_path.iterdir() if p.name.startswith("token.lock.")]
    assert len(state) == 1
    assert state[0].stat().st_mode & 0o777 == 0o600


def test_invalid_grant_retries_once_with_the_token_another_process_just_stored(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer(valid="t9")  # t0 is stale; a login in another process saved t9
    reads = iter(["t0", "t9"])

    class RacingStore(FileStore):
        def get(self):
            return next(reads, "t9")

    token = session(RacingStore(token_file), issuer, tmp_path).access_token()

    assert token == "access-1"
    assert issuer.used == ["t0", "t9"]


def test_invalid_grant_with_an_unchanged_token_reports_expiry_without_a_second_exchange(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("dead")
    issuer = FakeIssuer(valid="t9")
    with pytest.raises(InvalidGrant, match="make fpl-login"):
        session(FileStore(token_file), issuer, tmp_path).access_token()
    assert issuer.used == ["dead"]


def test_token_post_is_not_resent_after_an_ambiguous_failure(tmp_path):
    """A timeout after the server consumed the token must not replay the old refresh token."""
    posts = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": f"{ISSUER}/token"})
        posts.append(request.content)
        raise httpx.ReadTimeout("response lost", request=request)

    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    with pytest.raises(ApplyError, match="temporarily unreachable") as error:
        session(FileStore(token_file), respond, tmp_path).access_token()
    assert not isinstance(error.value, InvalidGrant)
    assert len(posts) == 1


def test_token_post_is_resent_when_the_connection_never_opened(tmp_path):
    attempts = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": f"{ISSUER}/token"})
        attempts.append(1)
        if len(attempts) == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "t1"})

    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    assert session(FileStore(token_file), respond, tmp_path).access_token() == "a"
    assert len(attempts) == 2


def test_rotated_token_survives_a_failed_save_and_is_stored_on_the_next_call(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer()
    failing = [True]

    class FlakyStore(FileStore):
        def set(self, token):
            if failing[0]:
                raise OSError("disk busy")
            super().set(token)

    with pytest.raises(ApplyError, match="could not be saved to the credential file"):
        session(FlakyStore(token_file), issuer, tmp_path).access_token()
    assert token_file.read_text() == "t0"  # the stored token is now consumed

    failing[0] = False
    monkey_cache = applier._access_token_cache
    monkey_cache.clear()
    token = session(FlakyStore(token_file), issuer, tmp_path).access_token()

    assert token_file.read_text() == "t1"  # the rotated token was recovered, never lost
    assert issuer.used == ["t0"]  # and the consumed token was not replayed
    assert token == "access-1"


def test_transient_save_failure_is_retried_before_giving_up(tmp_path):
    token_file = tmp_path / "refresh"
    token_file.write_text("t0")
    issuer = FakeIssuer()
    calls = []

    class OnceFlaky(FileStore):
        def set(self, token):
            calls.append(token)
            if len(calls) == 1:
                raise OSError("busy")
            super().set(token)

    assert session(OnceFlaky(token_file), issuer, tmp_path).access_token() == "access-1"
    assert token_file.read_text() == "t1"


def test_secret_file_store_has_its_own_lock_next_to_the_mounted_file(tmp_path, monkeypatch):
    monkeypatch.setattr(applier, "TOKEN_LOCK_PATH", tmp_path / "elsewhere" / "token.lock")
    secret = tmp_path / "secrets" / "fpl-token"
    secret.parent.mkdir()
    secret.write_text("t0")
    issuer = FakeIssuer()
    http = httpx.Client(transport=httpx.MockTransport(issuer))

    def call(_):
        monkeypatch.setattr(applier, "_access_token_cache", {})
        return AuthSession(SecretFileTokenStore(secret), authority=ISSUER, http=http).access_token()

    results = [call(i) for i in range(3)]

    assert results == ["access-1"] * 3
    assert issuer.used == ["t0"]
    assert (secret.parent / "fpl-token.lock").exists()
    assert not (tmp_path / "elsewhere").exists()
    assert json.loads(secret.parent.joinpath("fpl-token.lock.state").read_text())


def test_default_store_is_the_credential_file_in_a_private_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("FPL_CREDENTIAL_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    store = applier.default_token_store()
    assert isinstance(store, SecretFileTokenStore)
    assert store.path == tmp_path / ".config" / "fpl-agent" / "refresh-token"
    assert store.lock_path == store.path.with_name("refresh-token.lock")


def test_missing_or_empty_file_tells_the_owner_to_run_fpl_login(tmp_path):
    store = SecretFileTokenStore(tmp_path / "nope" / "refresh-token")
    with pytest.raises(applier.MissingCredentials, match="run `make fpl-login`"):
        store.get()
    (tmp_path / "empty").write_text("")
    with pytest.raises(applier.MissingCredentials, match="run `make fpl-login`"):
        SecretFileTokenStore(tmp_path / "empty").get()


def test_login_creates_private_directory_and_file_and_writes_only_there(tmp_path, monkeypatch):
    target = tmp_path / "cfg" / "fpl-agent" / "refresh-token"
    monkeypatch.setenv("FPL_CREDENTIAL_FILE", str(target))
    calls = []
    monkeypatch.setattr(
        applier.subprocess,
        "run",
        lambda cmd, **kw: (
            calls.append(cmd)
            or type("R", (), {"stdout": '{"refresh_token":"t0"}', "returncode": 44})()
        ),
    )
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    issuer = FakeIssuer()
    with httpx.Client(transport=httpx.MockTransport(issuer)) as http:
        monkeypatch.setattr(applier, "AUTHORITY", ISSUER)
        assert applier.run_fpl_login(http=http) == 0

    assert target.read_text() == "t1"
    assert target.stat().st_mode & 0o777 == 0o600
    assert target.parent.stat().st_mode & 0o777 == 0o700
    security = [c for c in calls if c[0] == "security"]
    assert [c[1] for c in security] == ["delete-generic-password"]  # the one-time cleanup


def test_login_says_when_it_removed_the_old_keychain_item(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FPL_CREDENTIAL_FILE", str(tmp_path / "d" / "refresh-token"))

    def run(cmd, **kw):
        code = 0 if cmd[0] == "security" else 0
        return type("R", (), {"stdout": '{"refresh_token":"t0"}', "returncode": code})()

    monkeypatch.setattr(applier.subprocess, "run", run)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    with httpx.Client(transport=httpx.MockTransport(FakeIssuer())) as http:
        assert applier.run_fpl_login(http=http) == 0
    assert "Removed the old Keychain copy" in capsys.readouterr().out


def test_refresh_never_invokes_the_security_cli(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError(f"security CLI invoked: {args}")

    monkeypatch.setattr(applier.subprocess, "run", forbidden)
    monkeypatch.setattr(applier.subprocess, "Popen", forbidden)
    path = tmp_path / "refresh-token"
    path.write_text("t0")
    store = SecretFileTokenStore(path)
    http = httpx.Client(transport=httpx.MockTransport(FakeIssuer()))
    assert AuthSession(store, authority=ISSUER, http=http).access_token() == "access-1"
    assert path.read_text() == "t1"
    assert not hasattr(applier, "KeychainTokenStore")


def _file_store_process(path, log, start):
    from pathlib import Path

    issuer = FakeIssuer(valid=Path(path).read_text())

    def respond(request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": f"{ISSUER}/token"})
        with open(log, "a") as stream:
            stream.write(parse_qs(request.content.decode())["refresh_token"][0] + "\n")
        time.sleep(0.05)
        return issuer(request)

    start.wait()
    http = httpx.Client(transport=httpx.MockTransport(respond))
    AuthSession(SecretFileTokenStore(path), authority=ISSUER, http=http).access_token()


def test_two_processes_on_the_credential_file_leave_one_valid_token(tmp_path):
    path = tmp_path / "refresh-token"
    path.write_text("t0")
    log = tmp_path / "exchanges"
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(2)
    workers = [
        ctx.Process(target=_file_store_process, args=(str(path), str(log), start)) for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(15)
        assert worker.exitcode == 0
    assert log.read_text().splitlines() == ["t0"]
    assert path.read_text() == "t1"
    assert (tmp_path / "refresh-token.lock").exists()
