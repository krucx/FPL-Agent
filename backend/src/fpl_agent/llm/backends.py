"""Backends behind the router (ADR 0002): Claude Code headless and Codex CLI on the owner's
subscriptions, and a generic OpenAI-compatible HTTP adapter whose key the caller supplies.

Prompts go over stdin or the request body, never the command line. Errors are redacted so no
key or token reaches a log or trace.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import httpx

from fpl_agent.llm import page_guard


class ProviderStatus(StrEnum):
    AVAILABLE = "available"
    CLI_MISSING = "cli_missing"
    NOT_LOGGED_IN = "not_logged_in"
    TOKEN_EXPIRED = "token_expired"
    USAGE_LIMIT = "usage_limit"
    TIMED_OUT = "timed_out"
    UNAVAILABLE = "unavailable"


class BackendError(Exception):
    """A backend failed; the router tries the next provider."""

    status = ProviderStatus.UNAVAILABLE


class CliMissingError(BackendError):
    status = ProviderStatus.CLI_MISSING


class NotLoggedInError(BackendError):
    status = ProviderStatus.NOT_LOGGED_IN


class TokenExpiredError(BackendError):
    status = ProviderStatus.TOKEN_EXPIRED


class UsageLimitError(BackendError):
    """The subscription or free tier is out of quota."""

    status = ProviderStatus.USAGE_LIMIT


class BackendTimeoutError(BackendError):
    status = ProviderStatus.TIMED_OUT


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
        web_search: bool = False,
    ) -> BackendResult: ...


@dataclass(frozen=True)
class ProcResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str], str, float], ProcResult]

_LIMIT = re.compile(
    r"usage limit|rate.?limit|limit reached|hit your limit|quota|too many requests", re.I
)
_EXPIRED = re.compile(
    r"(?:token|session) (?:has )?expired|expired (?:oauth |access |refresh )?(?:token|session)|"
    r"refresh_token_(?:reused|invalidated)|token (?:has been )?revoked",
    re.I,
)
_LOGIN = re.compile(
    r"not logged in|not signed in|run .{0,12}login|authentication required|"
    r"unauthorized|invalid (?:bearer|oauth|access|api) (?:token|key)|\b401\b",
    re.I,
)
_SECRET = re.compile(
    r"(sk-[\w-]{8,}|Bearer\s+[\w.~+/=-]+|(?:api[_-]?key|token)[\"'=:\s]+[\w.-]{8,})", re.I
)


def redact(text: str, limit: int = 300) -> str:
    return _SECRET.sub("[redacted]", text)[:limit]


def run_subprocess(
    argv: list[str], stdin: str, timeout: float, *, env: dict[str, str] | None = None
) -> ProcResult:
    try:
        p = subprocess.run(
            argv, input=stdin, capture_output=True, text=True, timeout=timeout, env=env
        )
    except FileNotFoundError:
        raise CliMissingError(f"{argv[0]} CLI is missing") from None
    except subprocess.TimeoutExpired:
        raise BackendTimeoutError(f"{argv[0]} timed out") from None
    except OSError as e:
        raise BackendError(f"{argv[0]} could not run: {type(e).__name__}") from None
    return ProcResult(p.returncode, p.stdout, p.stderr)


def run_claude(argv: list[str], stdin: str, timeout: float) -> ProcResult:
    path = os.environ.get("FPL_CLAUDE_OAUTH_TOKEN_FILE")
    if path is None:
        return run_subprocess(argv, stdin, timeout)
    try:
        token = Path(path).read_text().strip()
    except FileNotFoundError:
        token = ""
    except (OSError, UnicodeError):
        raise BackendError("Claude Code could not read the subscription token file") from None
    if not token:
        raise NotLoggedInError("Claude Code subscription token is missing")
    return run_subprocess(
        argv, stdin, timeout, env={**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": token}
    )


def _fail(what: str, detail: str) -> BackendError:
    for pattern, error in (
        (_LIMIT, UsageLimitError),
        (_EXPIRED, TokenExpiredError),
        (_LOGIN, NotLoggedInError),
    ):
        if pattern.search(detail):
            return error(f"{what}: {error.status}")
    return BackendError(what)


# WebFetch is left out of --allowedTools: the guard's approval is the only way to open a page.
_PAGE_GUARD = json.dumps(
    {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "WebFetch",
                    "hooks": [
                        {
                            "type": "command",
                            "command": shlex.join([sys.executable, "-I", page_guard.__file__]),
                            "timeout": 15,
                        }
                    ],
                }
            ]
        }
    }
)


class ClaudeCodeBackend:
    name = "claude"

    def __init__(
        self, *, runner: Runner = run_claude, binary: str = "claude", timeout: float = 180
    ) -> None:
        self._run, self._bin, self._timeout = runner, binary, timeout

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, Any] | None,
        model: str | None,
        web_search: bool = False,
    ) -> BackendResult:
        argv = [self._bin, "-p", "--output-format", "json", "--no-session-persistence"]
        # Only the research node asks for the web: it may search, and open the public pages the
        # guard approves. No call has any other tool.
        argv += ["--tools", "WebSearch,WebFetch" if web_search else "", "--strict-mcp-config"]
        if web_search:
            argv += ["--allowedTools", "WebSearch", "--settings", _PAGE_GUARD]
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
        if not isinstance(body, dict):
            raise _fail("claude returned an unexpected response", proc.stderr or proc.stdout)
        if proc.returncode != 0 or body.get("is_error"):
            if body.get("api_error_status") == 429:
                raise UsageLimitError("claude failed: usage_limit")
            raise _fail("claude failed", f"{body.get('result', '')}\n{proc.stderr}")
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
        web_search: bool = False,
    ) -> BackendResult:
        subscription_only = os.environ.get("FPL_CODEX_SUBSCRIPTION_ONLY") == "1"
        codex_home = os.environ.get("CODEX_HOME")
        if subscription_only and (not codex_home or not (Path(codex_home) / "auth.json").is_file()):
            raise NotLoggedInError("Codex ChatGPT sign-in file is missing")
        with tempfile.TemporaryDirectory(prefix="fpl-codex-") as d:
            out = Path(d) / "last.txt"
            argv = [
                self._bin,
                "exec",
                "--skip-git-repo-check",
                "--ephemeral",
                "--ignore-user-config",
                "--cd",
                d,
                "-s",
                "read-only",
                "-c",
                'web_search="live"' if web_search else 'web_search="disabled"',
                "--disable",
                "shell_tool",
                "--disable",
                "unified_exec",
                "--disable",
                "apps",
            ]
            if subscription_only:
                argv += [
                    "-c",
                    'cli_auth_credentials_store="file"',
                    "-c",
                    'forced_login_method="chatgpt"',
                ]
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
        web_search: bool = False,
    ) -> BackendResult:
        if web_search:
            raise BackendError(f"{self.name} cannot search the web")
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
        except httpx.TimeoutException:
            raise BackendTimeoutError(f"{self.name} timed out") from None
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
