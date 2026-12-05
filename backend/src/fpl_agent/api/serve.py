"""`fpl-agent serve`: run the local API (and the built frontend) on 127.0.0.1 only."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

import uvicorn

from fpl_agent.api.app import create_app

HOST = "127.0.0.1"  # the page is for this Mac only
# Only the container sets this: it must listen on its own interface, and Compose publishes the
# port on the host loopback address only.
BIND_HOST = os.getenv("FPL_BIND_HOST", HOST)


def add_parser(sub: Any) -> None:
    p = sub.add_parser("serve", help="serve the review page on localhost")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--scheduled", action="store_true", help="run scheduled Plans and notifications")
    p.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)


def _run(app: Any, host: str, port: int) -> None:
    uvicorn.run(app, host=host, port=port, log_level="warning")


def run(args: argparse.Namespace) -> int:
    _run(
        create_app(
            args.data_dir,
            schedule_enabled=args.scheduled,
            review_url=os.getenv("FPL_REVIEW_URL", f"http://{HOST}:{args.port}/review"),
        ),
        BIND_HOST,
        args.port,
    )
    return 0
