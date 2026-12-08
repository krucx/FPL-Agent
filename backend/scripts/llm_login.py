"""Install the owner's subscription credentials into the Compose credential bind mount."""

from __future__ import annotations

import getpass
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def credential_directory() -> Path:
    config = subprocess.check_output(
        ["docker", "compose", "-f", "compose.yaml", "config", "--format", "json"]
    )
    binds = json.loads(config)["services"]["backend"]["volumes"]
    source = next(bind["source"] for bind in binds if bind["target"] == "/run/secrets/fpl")
    directory = Path(source).resolve()
    repo = Path(__file__).resolve().parents[2]
    if directory.is_relative_to(repo):
        raise SystemExit("Set FPL_CREDENTIAL_DIR to an absolute path outside the checkout.")
    return directory


def write_secret(target: Path, content: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as secret:
        temporary = Path(secret.name)
        try:
            secret.write(content)
            secret.close()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Run make llm-login from a private, interactive terminal.")
    directory = credential_directory()
    auth_file = Path.home() / ".codex" / "auth.json"
    try:
        auth = json.loads(auth_file.read_text())
    except (OSError, ValueError):
        auth = None
    if not isinstance(auth, dict) or auth.get("auth_mode") != "chatgpt" or not auth.get("tokens"):
        raise SystemExit(
            "Sign in to Codex on the host with ChatGPT first. "
            """Run: codex -c 'cli_auth_credentials_store="file"' login"""
        )

    print("Authorize Claude Code in your browser and copy the setup token it displays.", flush=True)
    try:
        subprocess.run(["claude", "setup-token"], check=True)
        token = getpass.getpass("Paste the Claude setup token (hidden): ").strip()
    except FileNotFoundError:
        raise SystemExit("Install Claude Code on the host first.") from None
    except subprocess.CalledProcessError:
        raise SystemExit(
            "Claude setup-token failed. No Claude token was saved. Run make llm-login again."
        ) from None
    except (EOFError, KeyboardInterrupt):
        raise SystemExit(
            "\nClaude setup was cancelled. No Claude token was saved. Run make llm-login again."
        ) from None
    if not token.startswith("sk-ant-oat") or any(c.isspace() for c in token):
        raise SystemExit(
            "No Claude token was saved. Paste the subscription token from claude setup-token."
        )

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    codex_home = directory / "codex"
    if codex_home.is_symlink() or codex_home.resolve() == auth_file.parent.resolve():
        raise SystemExit("Use a dedicated Codex directory inside FPL_CREDENTIAL_DIR.")
    codex_home.mkdir(mode=0o700, exist_ok=True)
    codex_home.chmod(0o700)
    write_secret(directory / "claude-oauth-token", token + "\n")
    auth["OPENAI_API_KEY"] = None
    write_secret(codex_home / "auth.json", json.dumps(auth) + "\n")
    print(f"Saved both subscription sign-ins under {directory}. Checking from Compose next.")


if __name__ == "__main__":
    main()
