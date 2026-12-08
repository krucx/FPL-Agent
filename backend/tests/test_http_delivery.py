"""How the app sends responses: large bodies gzipped, hashed static files cached for good."""

import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


# A valid PNG well above the gzip threshold, which would still compress well.
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + _chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 0, 0, 0, 0))
    + _chunk(b"IDAT", bytes(8000))
    + _chunk(b"IEND", b"")
)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>" + " " * 2000)
    (dist / "assets" / "index-abc123.js").write_text("console.log('fpl');" * 200)
    (tmp_path / "data" / "images" / "players").mkdir(parents=True)
    (tmp_path / "data" / "images" / "players" / "123.png").write_bytes(PNG)
    return TestClient(
        create_app(tmp_path / "data", frontend_dist=dist), base_url="http://localhost"
    )


def test_large_json_is_gzipped_for_clients_that_accept_it(client: TestClient) -> None:
    response = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})

    assert response.headers["content-encoding"] == "gzip"
    assert "/api/runs" in response.json()["paths"]
    assert int(response.headers["content-length"]) < len(response.content) / 4


def test_small_json_and_images_are_sent_as_they_are(client: TestClient) -> None:
    small = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    image = client.get("/assets/players/123.png", headers={"Accept-Encoding": "gzip"})

    assert "content-encoding" not in small.headers
    assert image.status_code == 200
    assert "content-encoding" not in image.headers


def test_hashed_static_files_are_cached_for_good_and_the_page_is_revalidated(
    client: TestClient,
) -> None:
    script = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    page = client.get("/settings/strategy")

    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert script.headers["content-encoding"] == "gzip"
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-cache"
