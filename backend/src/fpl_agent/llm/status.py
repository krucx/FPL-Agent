"""Check whether each subscription can answer a tiny, data-free prompt."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from fpl_agent.llm.backends import (
    Backend,
    BackendError,
    ClaudeCodeBackend,
    CodexBackend,
    ProviderStatus,
)


def _check(backend: Backend) -> ProviderStatus:
    try:
        result = backend.complete("Reply with exactly OK.", system=None, schema=None, model=None)
    except BackendError as error:
        return error.status
    return ProviderStatus.AVAILABLE if result.text.strip() == "OK" else ProviderStatus.UNAVAILABLE


AVAILABLE = ProviderStatus.AVAILABLE
USAGE_LIMIT = ProviderStatus.USAGE_LIMIT
LABELS = {"claude": "Claude Code", "codex": "Codex"}


def subscription_status(
    on_checked: Callable[[str], None] = lambda _name: None,
) -> dict[str, ProviderStatus]:
    """Check both subscriptions at once; `on_checked(name)` as each one answers."""
    backends = (ClaudeCodeBackend(timeout=45), CodexBackend(timeout=45))

    def check(backend: Backend) -> ProviderStatus:
        status = _check(backend)
        on_checked(backend.name)
        return status

    with ThreadPoolExecutor(max_workers=len(backends)) as executor:
        return dict(
            zip((backend.name for backend in backends), executor.map(check, backends), strict=True)
        )


def summary(statuses: dict[str, ProviderStatus]) -> tuple[str, int]:
    """Plain words and an exit code. One provider at its usage limit does not fail the check.

    The check passes when a provider answers and every other one is only out of quota: its
    sign-in is saved and works again when the limit resets. A missing or rejected sign-in, or no
    provider answering, fails.
    """
    working = [LABELS.get(name, name) for name, status in statuses.items() if status == AVAILABLE]
    limited = [LABELS.get(name, name) for name, status in statuses.items() if status == USAGE_LIMIT]
    broken = [name for name, status in statuses.items() if status not in {AVAILABLE, USAGE_LIMIT}]
    if not working or broken:
        return "", 1
    if not limited:
        return f"{' and '.join(working)} work.", 0
    return (
        f"{' and '.join(working)} works. {' and '.join(limited)} is saved but at its usage "
        "limit; it works again when the limit resets.",
        0,
    )


def main() -> int:
    statuses = subscription_status()
    for name, status in statuses.items():
        print(f"{name}: {status}")
    message, code = summary(statuses)
    if message:
        print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
