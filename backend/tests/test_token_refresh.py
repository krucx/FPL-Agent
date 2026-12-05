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
                raise OSError("Keychain locked")
            super().set(token)

    with pytest.raises(ApplyError, match="could not be saved"):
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
