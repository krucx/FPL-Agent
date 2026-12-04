#!/usr/bin/env python3
"""Check local Markdown links and prompt references in workflow walkthroughs."""

from __future__ import annotations

import re
import sys
from pathlib import Path

LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
PROMPT = re.compile(r"\bprompt:\s*`([a-z0-9-]+@v[0-9]+)`", re.IGNORECASE)


def check(root: Path) -> list[str]:
    docs = root / "docs/workflows"
    prompt_root = root / "backend/src/fpl_agent/prompt_files"
    issues: list[str] = []
    prompts = {f"{path.parent.name}@{path.stem}" for path in prompt_root.glob("*/v*.toml")}
    for source in sorted(docs.glob("*.md")):
        text = source.read_text(encoding="utf-8")
        rel_source = source.relative_to(root).as_posix()
        for target in LINK.findall(text):
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            path = (source.parent / target).resolve()
            if not path.exists():
                issues.append(f"{rel_source}: dead link {target}")
        for prompt in PROMPT.findall(text):
            if prompt.lower() not in prompts:
                issues.append(f"{rel_source}: unknown prompt {prompt}")
    return issues


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    issues = check(root)
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    print("Workflow docs links and prompts are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
