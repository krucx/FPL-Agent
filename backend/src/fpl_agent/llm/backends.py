"""Backends behind the router (ADR 0002): Claude Code headless and Codex CLI on the owner's
subscriptions, and a generic OpenAI-compatible HTTP adapter whose key lives in the Keychain.

Prompts go over stdin or the request body, never the command line. Errors are redacted so no
key or token reaches a log or trace.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx


class BackendError(Exception):
    """A backend failed; the router tries the next provider."""


class UsageLimitError(BackendError):
    """The subscription or free tier is out of quota."""


@dataclass(frozen=True)
class BackendResult:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Backend(Protocol):
    name: str

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, Any] | None,
        model: str | None,
    ) -> BackendResult: ...


@dataclass(frozen=True)
class ProcResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str], str, float], ProcResult]

_LIMIT = re.compile(r"usage limit|rate.?limit|limit reached|quota|too many requests", re.I)
_SECRET = re.compile(
    r"(sk-[\w-]{8,}|Bearer\s+[\w.~+/=-]+|(?:api[_-]?key|token)[\"'=:\s]+[\w.-]{8,})", re.I
)


def redact(text: str, limit: int = 300) -> str:
    return _SECRET.sub("[redacted]", text)[:limit]


def run_subprocess(argv: list[str], stdin: str, timeout: float) -> ProcResult:
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BackendError(f"{argv[0]} could not run: {type(e).__name__}") from e
    return ProcResult(p.returncode, p.stdout, p.stderr)


def _fail(what: str, detail: str) -> BackendError:
    cls = UsageLimitError if _LIMIT.search(detail) else BackendError
    return cls(f"{what}: {redact(detail)}")


class ClaudeCodeBackend:
    name = "claude"

    def __init__(
        self, *, runner: Runner = run_subprocess, binary: str = "claude", timeout: float = 180
    ) -> None:
        self._run, self._bin, self._timeout = runner, binary, timeout

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, Any] | None,
        model: str | None,
    ) -> BackendResult:
        argv = [self._bin, "-p", "--output-format", "json", "--no-session-persistence"]
        argv += ["--tools", ""]
        if model:
            argv += ["--model", model]
        if system:
            argv += ["--system-prompt", system]
        if schema:
            argv += ["--json-schema", json.dumps(schema)]
        proc = self._run(argv, prompt, self._timeout)
        try:
            body = json.loads(proc.stdout)
        except json.JSONDecodeError:
            raise _fail(f"claude exited {proc.returncode}", proc.stderr or proc.stdout) from None
        if proc.returncode != 0 or body.get("is_error"):
            raise _fail("claude failed", str(body.get("result") or proc.stderr))
        structured = body.get("structured_output")
        text = json.dumps(structured) if structured is not None else str(body.get("result", ""))
        usage = body.get("usage") or {}
        return BackendResult(text, usage.get("input_tokens"), usage.get("output_tokens"))


class CodexBackend:
    name = "codex"

    def __init__(
        self, *, runner: Runner = run_subprocess, binary: str = "codex", timeout: float = 180
    ) -> None:
        self._run, self._bin, self._timeout = runner, binary, timeout

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, Any] | None,
        model: str | None,
    ) -> BackendResult:
        with tempfile.TemporaryDirectory(prefix="fpl-codex-") as d:
            out = Path(d) / "last.txt"
            argv = [self._bin, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only"]
            if model:
                argv += ["-m", model]
            if schema:
                sp = Path(d) / "schema.json"
                sp.write_text(json.dumps(schema))
                argv += ["--output-schema", str(sp)]
            argv += ["-o", str(out), "-"]
            stdin = f"{system}\n\n{prompt}" if system else prompt
            proc = self._run(argv, stdin, self._timeout)
            if proc.returncode != 0:
                raise _fail(f"codex exited {proc.returncode}", proc.stderr or proc.stdout)
            if not out.exists():
                raise BackendError("codex produced no final message")
            return BackendResult(out.read_text().strip())


class OpenAICompatBackend:
    """Any OpenAI-compatible /chat/completions endpoint (a hosted free tier)."""

    def __init__(
        self,
        *,
        base_url: str,
        default_model: str,
        key_provider: Callable[[], str],
        name: str = "openai_compat",
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60,
    ) -> None:
        self.name = name
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model, self._key = default_model, key_provider
        self._transport, self._timeout = transport, timeout

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, Any] | None,
        model: str | None,
    ) -> BackendResult:
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}
        ]
        body: dict[str, Any] = {"model": model or self._model, "messages": messages}
        if schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema, "strict": True},
            }
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout) as c:
                r = c.post(self._url, json=body, headers={"Authorization": f"Bearer {self._key()}"})
        except httpx.HTTPError as e:
            raise BackendError(f"{self.name} request failed: {type(e).__name__}") from e
        if r.status_code == 429:
            raise UsageLimitError(f"{self.name} rate limited")
        if r.status_code >= 400:
            raise BackendError(f"{self.name} HTTP {r.status_code}: {redact(r.text)}")
        data = r.json()
        usage = data.get("usage") or {}
        return BackendResult(
            data["choices"][0]["message"]["content"],
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
        )


def keychain_secret(service: str, account: str) -> str:
    """Read a secret from the macOS Keychain; the value is never logged."""
    p = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True,
        text=True,
    )
    if p.returncode != 0:
        raise BackendError(f"no Keychain item {service}/{account}")
    return p.stdout.strip()
