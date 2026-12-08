import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import httpx
import pytest

from fpl_agent.fpl_client import FplApiError, FplClient, FplRateLimited


def test_get_returns_body_and_fetch_timestamp(make_client, now):
    client: FplClient = make_client()
    r = client.get("/bootstrap-static/")
    assert r.path == "/bootstrap-static/"
    assert r.fetched_at == now
    assert "events" in r.body


def test_second_call_within_ttl_is_served_from_cache(make_client, requests_seen):
    client: FplClient = make_client(cache_ttl_s=60)
    client.get("/fixtures/")
    client.get("/fixtures/")
    assert len(requests_seen) == 1


def test_cache_expires_after_ttl(make_client, requests_seen, clock):
    client: FplClient = make_client(cache_ttl_s=60, min_interval_s=0)
    client.get("/fixtures/")
    clock.t += 61
    client.get("/fixtures/")
    assert len(requests_seen) == 2


def test_rate_limit_spaces_network_requests(make_client, clock):
    client: FplClient = make_client(min_interval_s=1.0)
    client.get("/bootstrap-static/")
    client.get("/fixtures/")
    assert clock.sleeps == [pytest.approx(1.0)]


def test_only_get_on_allow_listed_public_paths(make_client, requests_seen):
    client: FplClient = make_client()
    for bad in ("/my-team/123/", "/transfers/", "/login/", "/entry/1/transfers-latest/x"):
        with pytest.raises(ValueError):
            client.get(bad)
    assert requests_seen == []


@pytest.mark.parametrize(
    "path",
    [
        "/bootstrap-static/",
        "/fixtures/",
        "/element-summary/12/",
        "/event/14/live/",
        "/entry/123/",
        "/entry/123/history/",
        "/entry/123/transfers/",
        "/entry/123/event/14/picks/",
    ],
)
def test_spec_public_endpoints_are_allowed(make_client, routes, path):
    routes["/api" + path] = {}
    make_client().get(path)


def test_requests_carry_no_credentials(make_client, requests_seen):
    make_client().get("/bootstrap-static/")
    h = requests_seen[0].headers
    assert "cookie" not in h and "authorization" not in h
    assert requests_seen[0].method == "GET"


def test_http_error_raises_fpl_api_error(make_client, routes):
    client: FplClient = make_client()
    with pytest.raises(FplApiError, match="404"):
        client.get("/event/99/live/")


def test_network_failure_raises_fpl_api_error(clock, now):
    def boom(request):
        raise httpx.ConnectError("down")

    client = FplClient(
        transport=httpx.MockTransport(boom),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        wall_clock=lambda: now,
    )
    with pytest.raises(FplApiError, match="unreachable"):
        client.get("/bootstrap-static/")


@pytest.mark.parametrize("fresh", [False, True])
def test_concurrent_requests_for_one_resource_reach_fpl_once(fresh: bool) -> None:
    entered, release = threading.Event(), threading.Event()
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        entered.set()
        assert release.wait(10)
        return httpx.Response(200, json={"n": len(seen)})

    client = FplClient(transport=httpx.MockTransport(handler), min_interval_s=0)
    get = partial(client.get, "/fixtures/", fresh=fresh)
    with ThreadPoolExecutor(4) as pool:
        first = pool.submit(get)
        assert entered.wait(10)
        others = [pool.submit(get) for _ in range(3)]
        time.sleep(0.05)
        release.set()
        bodies = [f.result(10).body for f in (first, *others)]

    assert seen == ["/api/fixtures/"]
    assert bodies == [{"n": 1}] * 4

    # A later live read goes to FPL again, and what it reads replaces the cached copy.
    assert client.get("/fixtures/", fresh=True).body == {"n": 2}
    assert client.get("/fixtures/").body == {"n": 2} and len(seen) == 2


@pytest.mark.parametrize("header, wait", [({"Retry-After": "30"}, 30.0), ({}, None)])
def test_a_rate_limit_is_its_own_error_with_fpls_wait(header, wait) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(429, headers=header))
    client = FplClient(transport=transport, min_interval_s=0)

    with pytest.raises(FplRateLimited) as error:
        client.get("/fixtures/")

    assert error.value.retry_after_s == wait
    assert "rate limit" in str(error.value)
