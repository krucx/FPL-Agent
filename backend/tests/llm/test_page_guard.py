"""The research step may open public web pages and nothing else."""

from __future__ import annotations

import pytest

from fpl_agent.llm.page_guard import refusal

HOSTS = {
    "fpl.example.com": ["93.184.216.34", "2606:2800:220:1::1"],
    "lan.example.com": ["192.168.1.1"],
    "mixed.example.com": ["93.184.216.34", "127.0.0.1"],
    "mapped.example.com": ["::ffff:127.0.0.1"],
    "metadata.example.com": ["169.254.169.254"],
    "tempo": ["172.18.0.3"],
    "127.0.0.1": ["127.0.0.1"],
    "2130706433": ["127.0.0.1"],
}


def resolve(host: str) -> list[str]:
    if host not in HOSTS:
        raise OSError("unknown host")
    return HOSTS[host]


@pytest.mark.parametrize(
    "url",
    ["https://fpl.example.com/gw15?x=1", "http://FPL.example.com/", "https://fpl.example.com:443/"],
)
def test_public_pages_are_opened(url: str) -> None:
    assert refusal(url, resolve) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://lan.example.com/",
        "https://mixed.example.com/",
        "https://mapped.example.com/",
        "https://metadata.example.com/latest",
        "http://tempo:3200/",
        "https://127.0.0.1/",
        "https://2130706433/",
        "https://[::1]/",
        "https://fpl.example.com:8000/",
        "https://user:pw@fpl.example.com/",
        "https://127.0.0.1\\@fpl.example.com/",
        "https://unknown.example.com/",
        "file:///run/secrets/fpl/refresh-token",
        "ftp://fpl.example.com/",
        "https://fpl.example.com:bad/",
        "not a link",
        "",
        None,
    ],
)
def test_everything_else_is_refused(url: object) -> None:
    assert refusal(url, resolve)
