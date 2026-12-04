from __future__ import annotations

import json

from fpl_agent.notifications import FileQueueNotifier, MacOSNotifier
from fpl_agent.schedule import MANUAL_FALLBACK, REVIEW_URL


def test_notification_uses_native_clickthrough_and_includes_manual_fallback():
    calls: list[tuple[tuple[str, ...], dict]] = []

    def fake_run(args, **kwargs):
        calls.append((tuple(args), kwargs))

    notifier = MacOSNotifier(run=fake_run)
    notifier(
        {
            "title": "Plan ready",
            "body": "Review your Plan.",
            "url": REVIEW_URL,
            "urgent": True,
            "manual_fallback": MANUAL_FALLBACK,
        }
    )

    args, options = calls[0]
    assert args[0] == "terminal-notifier"
    assert args[args.index("-open") + 1] == REVIEW_URL
    message = args[args.index("-message") + 1]
    assert "Manual fallback: " + MANUAL_FALLBACK["text"] in message
    assert MANUAL_FALLBACK["url"] in message
    assert "-sound" in args and options["check"] is True


def test_container_notification_is_queued_for_host_helper_without_logging(tmp_path, capsys):
    notifier = FileQueueNotifier(tmp_path / "notifications")
    message = {
        "title": "Plan ready",
        "body": "Review your Plan.",
        "url": REVIEW_URL,
        "urgent": False,
        "manual_fallback": MANUAL_FALLBACK,
    }

    notifier(message)

    files = list((tmp_path / "notifications").glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text()) == message
    assert files[0].stat().st_mode & 0o777 == 0o600
    assert "Plan ready" not in capsys.readouterr().out
