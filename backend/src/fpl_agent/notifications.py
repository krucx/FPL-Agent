"""macOS notification delivery, isolated behind a callable with an injectable process runner."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from typing import Any


class MacOSNotifier:
    """Post native notifications through terminal-notifier, with a click-through review URL."""

    def __init__(
        self,
        *,
        run: Callable[..., Any] = subprocess.run,
        executable: str = "terminal-notifier",
    ) -> None:
        self._run = run
        self._executable = executable

    def __call__(self, notification: dict[str, Any]) -> None:
        fallback = notification["manual_fallback"]
        message = f"{notification['body']} Manual fallback: {fallback['text']} {fallback['url']}"
        args: Sequence[str] = (
            self._executable,
            "-title",
            str(notification["title"]),
            "-message",
            message,
            "-open",
            str(notification["url"]),
        )
        if notification.get("urgent"):
            args = (*args, "-sound", "default")
        self._run(args, check=True, capture_output=True, text=True)
