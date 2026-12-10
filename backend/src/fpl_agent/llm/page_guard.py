"""Decides whether the research step may open a page: public web addresses only (ADR 0011).

The Claude CLI runs this file before each WebFetch. WebFetch is not allowed without its approval,
so if it fails to run the page stays closed. Standard library only: it runs on its own.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import sys
from collections.abc import Callable
from urllib.parse import urlsplit

_HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")


def _resolve(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]


def refusal(url: object, resolve: Callable[[str], list[str]] = _resolve) -> str | None:
    """Why the page may not be opened, or None when every address of its host is public."""
    try:
        parts = urlsplit(str(url))
        host = parts.hostname or ""
        if (
            parts.scheme not in ("http", "https")
            or parts.port not in (None, 80, 443)
            or "@" in parts.netloc
            or not _HOST.fullmatch(host)
        ):
            return "Only ordinary public web pages can be opened."
        addresses = [ipaddress.ip_address(a) for a in resolve(host)]
    except (OSError, ValueError):
        return "The page's address could not be checked."
    if not addresses or not all(_public(a) for a in addresses):
        return "The page is not on the public web."
    return None


def _public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    mapped = getattr(address, "ipv4_mapped", None) or address
    return bool(mapped.is_global and not mapped.is_multicast)


def main() -> None:
    why = refusal(json.load(sys.stdin)["tool_input"]["url"])
    decision = {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny" if why else "allow",
        "permissionDecisionReason": why or "Public web page.",
    }
    print(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    main()
