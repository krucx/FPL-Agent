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


def main() -> int:
    statuses = subscription_status()
    for name, status in statuses.items():
        print(f"{name}: {status}")
    return int(any(status != ProviderStatus.AVAILABLE for status in statuses.values()))


if __name__ == "__main__":
    raise SystemExit(main())
