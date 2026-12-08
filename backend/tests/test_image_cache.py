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
                "/bootstrap-static/",
                now,
                {
                    "elements": players,
                    "teams": [{"id": 1, "code": 1}],
                    "events": [{"deadline_time": "2026-08-01T10:00:00Z"}],
                },
            )
        },
    )


def test_warmup_caches_success_and_is_idempotent(tmp_path):
    calls = []
    cache = ImageCache(tmp_path, get=lambda url, **kw: calls.append(url) or Reply(), delay=0)
    snap = snapshot(
        [{"id": 123, "photo": "123.jpg", "team": 1}, {"id": 456, "photo": "456.jpg", "team": 1}]
    )

    progress = []
    first = cache.warm(snap, progress=lambda done, total: progress.append((done, total)))
    second = cache.warm(snap)

    assert first.cached == 3 and first.already_present == 0
    assert second.already_present == 3 and second.cached == 0
    assert len(calls) == 3
    assert progress[-1] == (3, 3)
    assert cache.get("players", "123") == PNG_FIXTURE


def test_player_photo_uses_current_premier_league_asset_url(tmp_path):
    urls = []
    expected = "https://resources.premierleague.com/premierleague26/photos/players/110x140/123.png"

    def fetch(url, **_kwargs):
        urls.append(url)
        return Reply() if url == expected else Reply(403)

    cache = ImageCache(tmp_path, get=fetch, delay=0)

    assert cache.fetch("players", "123", player_prefix="premierleague26") is True
    assert urls == [expected]


def test_season_photo_prefix_comes_from_first_event_deadline():
    from fpl_agent.image_cache import player_photo_prefix

    snap = snapshot([{"photo": "123.jpg"}])
    assert player_photo_prefix(snap) == "premierleague26"


def test_player_photo_falls_back_in_order_and_remembers_working_form(tmp_path):
    urls = []
    expected = "https://resources.premierleague.com/premierleague/photos/players/110x140/123.png"

    def fetch(url, **_kwargs):
        urls.append(url)
        return Reply() if url == expected else Reply(403)

    cache = ImageCache(tmp_path, get=fetch, delay=0)
    snap = snapshot([{"id": 123, "photo": "123.jpg", "team": 1}])

    cache.warm(snap)

    photo_urls = [url for url in urls if "/photos/players/" in url]
    assert photo_urls == [
        "https://resources.premierleague.com/premierleague26/photos/players/110x140/123.png",
        "https://resources.premierleague.com/premierleague25/photos/players/110x140/123.png",
        expected,
    ]
    assert cache._player_source("premierleague26", "123") == "premierleague"
    cache._path("players", "123").unlink()
    urls.clear()
    assert cache.fetch("players", "123", player_prefix="premierleague26") is True
    assert [url for url in urls if "/photos/players/" in url] == [expected]


def test_negative_photo_records_are_scoped_to_derived_season(tmp_path):
    cache = ImageCache(tmp_path, get=lambda *_args, **_kwargs: Reply(403), delay=0)
    cache._remember_negative("players", "123", status_code=403, player_prefix="premierleague26")

    assert cache._is_negative("players", "123", player_prefix="premierleague26")
    assert not cache._is_negative("players", "123", player_prefix="premierleague27")


def test_old_photo_url_negative_records_are_retried_after_source_change(tmp_path):
    calls = []
    cache = ImageCache(
        tmp_path,
        get=lambda *_args, **_kwargs: calls.append(1) or Reply(),
        delay=0,
    )
    cache._negative_path.parent.mkdir(parents=True)
    cache._negative_path.write_text('{"players/123":"403|2026-12-04T19:12:52+00:00"}')

    assert cache.fetch("players", "123") is True
    assert len(calls) == 1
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


def test_access_denied_is_negative_cached_and_retried_after_expiry(tmp_path):
    calls = []
    cache = ImageCache(
        tmp_path,
        get=lambda *_a, **_kw: calls.append(1) or Reply(403),
        delay=0,
        backoff=0,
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


def test_warm_remembers_access_denied_without_retrying_every_pass(tmp_path):
    calls = []
    cache = ImageCache(
        tmp_path,
        get=lambda *_a, **_kw: calls.append(1) or Reply(403),
        delay=0,
        backoff=0,
    )
    snap = snapshot([{"id": 1, "photo": "789.jpg", "team": 1}])

    first = cache.warm(snap)
    second = cache.warm(snap)

    assert first.without_upstream == 2
    assert second.without_upstream == 2
    assert len(calls) == 4  # Three player URL forms and one club badge on the first pass.
    assert cache.counts(snap) == {
        "cached": 0,
        "missing": 0,
        "no_photo": 0,
        "upstream_denied": 1,
        "total": 1,
    }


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


def test_warm_accepts_alphanumeric_photo_codes_and_reuses_disk_cache(tmp_path):
    calls = []
    cache = ImageCache(tmp_path, get=lambda url, **kw: calls.append(url) or Reply(), delay=0)
    snap = snapshot([{"photo": "abc123.jpg", "team": 1}])

    result = cache.warm(snap)
    restarted = ImageCache(tmp_path, get=lambda *_a, **_kw: calls.append("unexpected") or Reply())

    assert result.cached == 2
    assert restarted.get("players", "abc123") == PNG_FIXTURE
    assert len(calls) == 2


def test_warm_prioritizes_requested_players(tmp_path):
    calls = []
    cache = ImageCache(
        tmp_path, get=lambda url, **kw: calls.append(url) or Reply(), delay=0, workers=1
    )
    snap = snapshot(
        [{"id": 123, "photo": "123.jpg", "team": 1}, {"id": 456, "photo": "456.jpg", "team": 1}]
    )

    cache.warm(snap, priority_players=[456])

    assert calls[0].endswith("/110x140/456.png")


def test_counts_distinguishes_cached_missing_and_known_no_photo(tmp_path):
    cache = ImageCache(tmp_path, get=lambda *_a, **_kw: Reply(404), delay=0)
    snap = snapshot([{"photo": "123.jpg"}, {"photo": "456.jpg"}, {"photo": "789.jpg"}])
    ImageCache._atomic_write(tmp_path / "images/players/123.png", PNG_FIXTURE)
    cache._remember_negative("players", "456", player_prefix="premierleague26")
    cache._remember_negative("players", "789", status_code=403, player_prefix="premierleague26")

    assert cache.counts(snap) == {
        "cached": 1,
        "missing": 0,
        "no_photo": 1,
        "upstream_denied": 1,
        "total": 3,
    }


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


def test_counts_reads_the_cache_listing_not_each_photo(tmp_path, monkeypatch):
    """Image status lists the cache once and reads the negative entries once (#182)."""
    cache = ImageCache(tmp_path, get=lambda *_a, **_kw: Reply(404), delay=0)
    snap = snapshot([{"photo": f"{code}.jpg"} for code in range(1, 41)])
    for code in range(1, 31):
        ImageCache._atomic_write(tmp_path / f"images/players/{code}.png", PNG_FIXTURE)
    cache._remember_negative("players", "31", player_prefix="premierleague26")
    negative_reads = 0
    read_negative = ImageCache._negative

    def counted(self):
        nonlocal negative_reads
        negative_reads += 1
        return read_negative(self)

    monkeypatch.setattr(ImageCache, "_negative", counted)
    monkeypatch.setattr(ImageCache, "get", lambda *_a: (_ for _ in ()).throw(AssertionError))

    assert cache.counts(snap) == {
        "cached": 30,
        "missing": 9,
        "no_photo": 1,
        "upstream_denied": 0,
        "total": 40,
    }
    assert negative_reads == 1
