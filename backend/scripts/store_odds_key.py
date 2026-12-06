"""Prompt for The Odds API key and store it in the private credential directory."""

from __future__ import annotations

import getpass
import os
from pathlib import Path

target = Path.home() / ".config" / "fpl-agent" / "odds-api-key"
secret = getpass.getpass("The Odds API key: ").strip()
if not secret:
    raise SystemExit("API key cannot be empty")

target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
target.parent.chmod(0o700)
descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(descriptor, "w") as output:
    output.write(secret)
target.chmod(0o600)
print(f"Saved {target}")
