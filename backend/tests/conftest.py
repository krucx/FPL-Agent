import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest


@pytest.fixture(autouse=True)
def isolated_token_state(tmp_path, monkeypatch):
    """Token refresh tests never touch the owner's real lock or caches."""
    from fpl_agent import applier

    monkeypatch.setattr(applier, "TOKEN_LOCK_PATH", tmp_path / "default-token.lock")
    monkeypatch.setattr(applier, "_access_token_cache", {})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("FPL_CREDENTIAL_FILE", raising=False)


@pytest.fixture(autouse=True)
def never_read_real_credentials(monkeypatch):
    """Application tests always see a missing fake token store, never the owner's real file."""
    from fpl_agent import image_cache as image_cache_module
    from fpl_agent.api import app as app_module
    from fpl_agent.applier import MissingCredentials
    from fpl_agent.workflow import service as workflow_service

    class EmptyTokenStore:
        def get(self):
            raise MissingCredentials("test has no FPL credentials")

        def set(self, _token):
            raise AssertionError("tests must not persist FPL credentials")

    monkeypatch.setattr(app_module, "default_token_store", EmptyTokenStore)
    monkeypatch.setattr(workflow_service, "default_token_store", EmptyTokenStore)

    class FakeImage:
        status_code = 200
        content = (Path(__file__).parent / "fixtures" / "tiny.png").read_bytes()
        headers = {"content-type": "image/png"}

        @staticmethod
        def raise_for_status():
            return None

    monkeypatch.setattr(image_cache_module.httpx, "get", lambda *_args, **_kwargs: FakeImage())


FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)  # GW14 deadline is 2026-12-05T11:00Z


def load(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def now() -> datetime:
    return NOW


@pytest.fixture
def routes() -> dict[str, object]:
    return {
        "/api/bootstrap-static/": load("bootstrap-static.json"),
        "/api/fixtures/": load("fixtures.json"),
    }


@pytest.fixture
def requests_seen() -> list[httpx.Request]:
    return []


@pytest.fixture
def transport(routes: dict[str, object], requests_seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(request)
        if request.url.path in routes:
            return httpx.Response(200, json=routes[request.url.path])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


class FakeClock:
    """Deterministic monotonic clock; sleeping advances it."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def make_client(
    transport: httpx.MockTransport, clock: FakeClock, now: datetime
) -> Callable[..., object]:
    from fpl_agent.fpl_client import FplClient

    def make(**kw: object) -> FplClient:
        return FplClient(
            transport=transport,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            wall_clock=lambda: now,
            **kw,  # type: ignore[arg-type]
        )

    return make


# The review fixtures' one outstanding forward (id 99): these tests are about approving and editing
# a Plan that buys him, so the owner has Accepted him. Only Accepted players can be bought (#196).
from fpl_agent.workflow.service import WorkflowService  # noqa: E402

ACCEPTED_TARGET = 99


@pytest.fixture
def accepted_target(monkeypatch):
    original = WorkflowService.current_rules

    def current_rules(self):
        rules = original(self)
        return replace(rules, accepted=rules.accepted | {ACCEPTED_TARGET})

    monkeypatch.setattr(WorkflowService, "current_rules", current_rules)
