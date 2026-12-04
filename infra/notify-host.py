#!/usr/bin/env python3
"""Consume notification messages from the shared data folder on macOS."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path


def deliver(path: Path) -> None:
    try:
        notification = json.loads(path.read_text(encoding="utf-8"))
        fallback = notification["manual_fallback"]
        message = f"{notification['body']} Manual fallback: {fallback['text']} {fallback['url']}"
        args = ["terminal-notifier", "-title", str(notification["title"]), "-message", message,
                "-open", str(notification["url"])]
        if notification.get("urgent"):
            args.extend(["-sound", "default"])
        subprocess.run(args, check=True, capture_output=True, text=True)
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError):
        return
    path.unlink(missing_ok=True)


if __name__ == "__main__":
    queue = Path(os.environ.get("FPL_DATA_DIR", "")) / "notifications"
    if not os.environ.get("FPL_DATA_DIR"):
        raise SystemExit("Set FPL_DATA_DIR to the Compose data directory")
    while True:
        for message_path in sorted(queue.glob("*.json")):
            deliver(message_path)
        time.sleep(1)
