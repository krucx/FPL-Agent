from __future__ import annotations

import json
import subprocess

import httpx
import pytest

from fpl_agent.llm.backends import (
    BackendError,
    ClaudeCodeBackend,
    CodexBackend,
    OpenAICompatBackend,
    ProcResult,
    UsageLimitError,
    redact,
)

SCHEMA: dict[str, object] = {"type": "object", "properties": {"a": {"type": "integer"}}}


class FakeRunner:
    def __init__(self, result: ProcResult, write_output: str | None = None) -> None:
        self.result = result
        self.write_output = write_output
        self.argv: list[str] = []
        self.stdin = ""

    def __call__(self, argv: list[str], stdin: str, timeout: float) -> ProcResult:
        self.argv, self.stdin = argv, stdin
        if self.write_output is not None:
            out = argv[argv.index("-o") + 1]
            with open(out, "w") as f:
                f.write(self.write_output)
        return self.result


def test_claude_builds_headless_command_and_parses_structured_output() -> None:
    body = {
        "is_error": False,
        "result": "",
        "structured_output": {"a": 1},
        "usage": {"input_tokens": 10, "output_tokens": 3},
    }
    r = FakeRunner(ProcResult(0, json.dumps(body), ""))
    res = ClaudeCodeBackend(runner=r).complete("hello", system="sys", schema=SCHEMA, model="sonnet")
    assert json.loads(res.text) == {"a": 1}
    assert (res.input_tokens, res.output_tokens) == (10, 3)
    assert r.argv[:2] == ["claude", "-p"]
    assert r.argv[r.argv.index("--model") + 1] == "sonnet"
    assert json.loads(r.argv[r.argv.index("--json-schema") + 1]) == SCHEMA
    assert r.argv[r.argv.index("--system-prompt") + 1] == "sys"
    assert r.stdin == "hello"  # the prompt never goes on the command line


def test_claude_plain_text_result() -> None:
    r = FakeRunner(ProcResult(0, json.dumps({"is_error": False, "result": "hi"}), ""))
    assert (
        ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None).text == "hi"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"is_error": True, "result": "5-hour usage limit reached"},
        {
            "subtype": "success",
            "is_error": True,
            "result": "You've hit your 5-hour limit · resets 8:10pm (UTC)",
            "api_error_status": 429,
        },
    ],
)
def test_claude_usage_limit_is_distinguished(body: dict[str, object]) -> None:
    r = FakeRunner(ProcResult(1, json.dumps(body), ""))
    with pytest.raises(UsageLimitError):
        ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None)


def test_claude_other_failure_is_a_backend_error() -> None:
    r = FakeRunner(ProcResult(2, "", "boom"))
    with pytest.raises(BackendError):
        ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None)


def test_codex_reads_last_message_file() -> None:
    r = FakeRunner(ProcResult(0, "", ""), write_output='{"a": 2}')
    res = CodexBackend(runner=r).complete("p", system="sys", schema=SCHEMA, model="gpt-x")
    assert json.loads(res.text) == {"a": 2}
    assert "--output-schema" in r.argv and r.argv[r.argv.index("-m") + 1] == "gpt-x"
    assert r.stdin.startswith("sys") and r.stdin.endswith("p")


def test_codex_usage_limit() -> None:
    r = FakeRunner(ProcResult(1, "", "You've hit your usage limit"))
    with pytest.raises(UsageLimitError):
        CodexBackend(runner=r).complete("p", system=None, schema=None, model=None)


def _compat(handler: httpx.MockTransport) -> OpenAICompatBackend:
    return OpenAICompatBackend(
        base_url="https://llm.example/v1",
        default_model="free-model",
        key_provider=lambda: "sk-SECRET123456789",
        transport=handler,
    )


def test_openai_compat_posts_chat_completion_with_bearer_key() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"a": 3}'}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 2},
            },
        )

    res = _compat(httpx.MockTransport(handler)).complete("p", system="s", schema=SCHEMA, model=None)
    assert json.loads(res.text) == {"a": 3} and res.input_tokens == 7
    req = seen[0]
    assert str(req.url) == "https://llm.example/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sk-SECRET123456789"
    body = json.loads(req.content)
    assert body["model"] == "free-model"
    assert body["response_format"]["type"] == "json_schema"


def test_openai_compat_429_is_usage_limit_and_error_hides_key() -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(429, text="slow down sk-SECRET123456789"))
    with pytest.raises(UsageLimitError) as e:
        _compat(t).complete("p", system=None, schema=None, model=None)
    assert "SECRET" not in str(e.value)
    t = httpx.MockTransport(lambda r: httpx.Response(500, text="oops sk-SECRET123456789"))
    with pytest.raises(BackendError) as e2:
        _compat(t).complete("p", system=None, schema=None, model=None)
    assert "SECRET" not in str(e2.value)


def test_redact_masks_keys_and_tokens() -> None:
    s = "Authorization: Bearer abc.def-123 key sk-ant-oat01-ZZZZZZZZZZZZ and sk-1234567890abcd"
    out = redact(s)
    assert "abc.def" not in out and "ZZZZ" not in out and "1234567890" not in out


def test_claude_runs_with_no_tools_and_no_mcp_servers() -> None:
    r = FakeRunner(ProcResult(0, json.dumps({"is_error": False, "result": "hi"}), ""))
    ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None)
    assert r.argv[r.argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in r.argv


def test_codex_runs_with_no_tools_even_outside_subscription_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FPL_CODEX_SUBSCRIPTION_ONLY", raising=False)
    r = FakeRunner(ProcResult(0, "", ""), write_output='{"a": 2}')
    CodexBackend(runner=r).complete("p", system=None, schema=None, model=None)
    assert "--ignore-user-config" in r.argv and 'web_search="disabled"' in r.argv
    disabled = {r.argv[i + 1] for i, arg in enumerate(r.argv) if arg == "--disable"}
    assert {"shell_tool", "unified_exec", "apps"} <= disabled


def test_claude_searches_and_opens_public_pages_only_when_asked() -> None:
    r = FakeRunner(ProcResult(0, json.dumps({"is_error": False, "result": "hi"}), ""))
    ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None, web_search=True)
    assert r.argv[r.argv.index("--tools") + 1] == "WebSearch,WebFetch"
    # WebFetch is not allowed up front: only the page guard's approval lets a page be opened, so
    # a guard that cannot run means no page.
    assert r.argv[r.argv.index("--allowedTools") + 1] == "WebSearch"
    settings = json.loads(r.argv[r.argv.index("--settings") + 1])
    (guard,) = settings["hooks"]["PreToolUse"]
    assert guard["matcher"] == "WebFetch"
    asked = json.dumps({"tool_input": {"url": "https://127.0.0.1/"}})
    ran = subprocess.run(
        guard["hooks"][0]["command"], shell=True, input=asked, capture_output=True, text=True
    )
    assert json.loads(ran.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "--strict-mcp-config" in r.argv  # still no MCP servers

    ClaudeCodeBackend(runner=r).complete("p", system=None, schema=None, model=None)
    assert "--settings" not in r.argv


def test_codex_web_search_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FPL_CODEX_SUBSCRIPTION_ONLY", raising=False)
    r = FakeRunner(ProcResult(0, "", ""), write_output='{"a": 2}')
    CodexBackend(runner=r).complete("p", system=None, schema=None, model=None, web_search=True)
    assert 'web_search="live"' in r.argv and 'web_search="disabled"' not in r.argv
    disabled = {r.argv[i + 1] for i, arg in enumerate(r.argv) if arg == "--disable"}
    assert {"shell_tool", "unified_exec", "apps"} <= disabled  # no other tool comes back


def test_openai_compat_cannot_search_the_web() -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    with pytest.raises(BackendError):
        _compat(t).complete("p", system=None, schema=None, model=None, web_search=True)
