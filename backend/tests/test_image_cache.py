from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fpl_agent.fpl_client import FplResponse
from fpl_agent.image_cache import ImageCache
from fpl_agent.snapshot import Snapshot

PNG_FIXTURE = (Path(__file__).parent / "fixtures" / "tiny.png").read_bytes()


class Reply:
    def __init__(self, status=200, content=PNG_FIXTURE):
        self.status_code = status
        self.content = content
        self.headers = {"content-type": "image/png"}

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError("bad response", request=None, response=None)


def snapshot(players):
    now = datetime.now(UTC)
    return Snapshot(
        1,
        now,
        {
            "/bootstrap-static/": FplResponse(
                "/bootstrap-static/", now, {"elements": players, "teams": [{"id": 1, "code": 1}]}
            )
        },
    )


def test_warmup_caches_success_and_is_idempotent(tmp_path):
    calls = []
    cache = ImageCache(tmp_path, get=lambda url, **kw: calls.append(url) or Reply(), delay=0)
    snap = snapshot([{"photo": "123.jpg", "team": 1}, {"photo": "456.jpg", "team": 1}])

    progress = []
    first = cache.warm(snap, progress=lambda done, total: progress.append((done, total)))
    second = cache.warm(snap)

    assert first.cached == 3 and first.already_present == 0
    assert second.already_present == 3 and second.cached == 0
    assert len(calls) == 3
    assert progress[-1] == (3, 3)
    assert cache.get("players", "123") == PNG_FIXTURE


def test_404_is_negative_cached_and_retried_after_expiry(tmp_path):
    calls = []
    cache = ImageCache(
        tmp_path,
        get=lambda *_a, **_kw: calls.append(1) or Reply(404),
        delay=0,
        negative_ttl=timedelta(days=1),
    )
    cache.fetch("players", "789")
    cache.fetch("players", "789")
    assert len(calls) == 1
    cache._now = lambda: datetime.now(UTC) + timedelta(days=2)
    cache.fetch("players", "789")
    assert len(calls) == 2


def test_warm_reports_and_retains_known_missing_images(tmp_path):
    cache = ImageCache(tmp_path, get=lambda *_a, **_kw: Reply(404), delay=0)
    snap = snapshot([{"photo": "789.jpg", "team": 1}])
    first = cache.warm(snap)
    second = cache.warm(snap)
    assert first.without_upstream == 2
    assert second.without_upstream == 2
    assert second.already_present == 0


def test_timeout_retries_and_same_asset_fetches_once(tmp_path):
    import httpx

    calls = []

    def get(*_a, **_kw):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.TimeoutException("slow")
        return Reply()

    cache = ImageCache(tmp_path, get=get, delay=0, backoff=0)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: cache.fetch("clubs", "1"), range(2)))
    assert results == [True, True]
    assert len(calls) == 2


def test_partial_file_is_not_served(tmp_path):
    cache = ImageCache(tmp_path, get=lambda *_a, **_kw: Reply(), delay=0)
    path = tmp_path / "images/players/4.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"partial")
    assert cache.get("players", "4") is None


def test_warm_images_cli_uses_the_latest_snapshot(tmp_path, capsys):
    from fpl_agent import cli
    from fpl_agent.snapshot import SnapshotStore

    snap = snapshot([{"photo": "123.jpg", "team": 1}])
    SnapshotStore(tmp_path).save(snap)
    code = cli.main(["warm-images", "--data-dir", str(tmp_path)])
    output = capsys.readouterr().out
    assert code == 0
    assert "cached: 2" in output
    assert "already present: 0" in output
    assert "without upstream image: 0" in output
