"""macOS notification delivery, isolated behind a callable with an injectable process runner."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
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


class FileQueueNotifier:
    """Queue notifications in the shared data directory for the host helper."""

    def __init__(self, queue_dir: Path | str) -> None:
        self.queue_dir = Path(queue_dir)

    def __call__(self, notification: dict[str, Any]) -> None:
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        path = self.queue_dir / f"{uuid.uuid4().hex}.json"
        fd, temp_name = tempfile.mkstemp(dir=self.queue_dir, prefix=".notification.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(notification, file)
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, path)
        finally:
            Path(temp_name).unlink(missing_ok=True)


def configured_notifier() -> Any:
    """Use the host helper in Compose; native notification remains the local default."""
    queue_dir = os.getenv("FPL_NOTIFICATION_QUEUE_DIR")
    if queue_dir:
        return FileQueueNotifier(queue_dir)
    return MacOSNotifier()
