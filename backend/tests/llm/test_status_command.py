"""`python -m fpl_agent.llm.status`, the final check of make llm-login, with fake CLIs."""

import json
import shlex

import pytest

from fpl_agent.llm import status

LIMIT = "You've hit your limit · resets at noon"
NOT_LOGGED_IN = "Not logged in. Please run /login"
EXPIRED = "Refresh token expired [private test value]"


def fake_clis(tmp_path, monkeypatch, claude, codex):
    """Each argument is None (no CLI) or the diagnostic that CLI prints; "" means it answers."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.delenv("FPL_CLAUDE_OAUTH_TOKEN_FILE", raising=False)
    if claude is not None:
        body = shlex.quote(json.dumps({"is_error": bool(claude), "result": claude or "OK"}))
        script = bin_dir / "claude"
        script.write_text(f"#!/bin/sh\nprintf '%s\\n' {body}\nexit {int(bool(claude))}\n")
        script.chmod(0o700)
    if codex is not None:
        script = bin_dir / "codex"
        if codex:
            script.write_text(f"#!/bin/sh\nprintf '%s\\n' {shlex.quote(codex)} >&2\nexit 1\n")
        else:
            script.write_text(
                "#!/bin/sh\n"
                'while [ "$#" -gt 1 ] && [ "$1" != \'-o\' ]; do shift; done\n'
                'printf OK > "$2"\n'
            )
        script.chmod(0o700)


def test_one_provider_at_its_limit_does_not_fail_the_check(tmp_path, monkeypatch, capsys):
    fake_clis(tmp_path, monkeypatch, claude="", codex=LIMIT)

    assert status.main() == 0

    out = capsys.readouterr().out
    assert "Claude Code works." in out
    assert "Codex is saved but at its usage limit" in out


def test_the_limited_provider_may_be_either_one(tmp_path, monkeypatch, capsys):
    fake_clis(tmp_path, monkeypatch, claude=LIMIT, codex="")

    assert status.main() == 0
    out = capsys.readouterr().out
    assert "Codex works." in out and "Claude Code is saved but at its usage limit" in out


def test_both_available_passes(tmp_path, monkeypatch, capsys):
    fake_clis(tmp_path, monkeypatch, claude="", codex="")

    assert status.main() == 0
    assert "Claude Code and Codex work." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("claude", "codex"),
    [
        (LIMIT, LIMIT),  # nobody can answer
        ("", NOT_LOGGED_IN),  # a missing sign-in
        ("", EXPIRED),  # a rejected sign-in
        (NOT_LOGGED_IN, LIMIT),  # a missing sign-in beside a limit
        ("", None),  # a CLI that is not installed
    ],
)
def test_it_fails_when_no_provider_answers_or_a_sign_in_is_missing(
    tmp_path, monkeypatch, claude, codex
):
    fake_clis(tmp_path, monkeypatch, claude=claude, codex=codex)

    assert status.main() == 1
