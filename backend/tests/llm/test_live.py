"""Opt-in smoke test against the real CLIs on the owner's subscriptions.

Skipped unless FPL_LIVE_LLM=1; never runs in `make check`.
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

from fpl_agent.llm.backends import ClaudeCodeBackend, CodexBackend

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "integer"}},
    "required": ["answer"],
    "additionalProperties": False,
}
live = pytest.mark.skipif(os.environ.get("FPL_LIVE_LLM") != "1", reason="set FPL_LIVE_LLM=1")


@live
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude not installed")
def test_claude_real_call() -> None:
    r = ClaudeCodeBackend().complete(
        "What is 2+2? Answer as JSON.", system=None, schema=SCHEMA, model=None
    )
    assert json.loads(r.text)["answer"] == 4


@live
@pytest.mark.skipif(shutil.which("codex") is None, reason="codex not installed")
def test_codex_real_call() -> None:
    r = CodexBackend().complete(
        "What is 2+2? Answer as JSON.", system=None, schema=SCHEMA, model=None
    )
    assert json.loads(r.text)["answer"] == 4
