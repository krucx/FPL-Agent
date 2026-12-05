#!/usr/bin/env python3
"""Check local Markdown links and prompt references in workflow walkthroughs."""

from __future__ import annotations

import re
import sys
from pathlib import Path

LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
PROMPT = re.compile(r"\bprompt:\s*`([a-z0-9-]+@v[0-9]+)`", re.IGNORECASE)
MERMAID = re.compile(r"```mermaid\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)
FLOWCHART = re.compile(r"^(?:flowchart|graph)\s+(?:TB|TD|BT|RL|LR)\s*$", re.IGNORECASE)
NODE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*)\s*(?:\[[^\]]*\]|\{[^}]*\}|\([^)]*\))")
EDGE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:\[[^\]]*\]|\{[^}]*\}|\([^)]*\))?"
    r"\s*(?:-->|---|-.->|==>)\s*(?:\|[^|]*\|\s*)?"
    r"([A-Za-z][A-Za-z0-9_]*)\s*(?:\[[^\]]*\]|\{[^}]*\}|\([^)]*\))?\s*$"
)


def valid_mermaid_structure(block: str) -> bool:
    """Check the intentionally small flowchart subset used by these docs."""
    lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
    if len(lines) < 2 or not FLOWCHART.fullmatch(lines[0]):
        return False
    declared = set(NODE.findall("\n".join(lines[1:])))
    edges = [EDGE.fullmatch(line) for line in lines[1:]]
    return bool(edges) and all(
        edge is not None and edge.group(1) in declared and edge.group(2) in declared
        for edge in edges
    )


def check(root: Path) -> list[str]:
    docs = root / "docs/workflows"
    prompt_root = root / "backend/src/fpl_agent/prompt_files"
    issues: list[str] = []
    prompts = {f"{path.parent.name}@{path.stem}" for path in prompt_root.glob("*/v*.toml")}
    for source in sorted(docs.glob("*.md")):
        text = source.read_text(encoding="utf-8")
        rel_source = source.relative_to(root).as_posix()
        diagrams = MERMAID.findall(text)
        if not diagrams:
            issues.append(f"{rel_source}: missing Mermaid diagram")
        elif not all(valid_mermaid_structure(diagram) for diagram in diagrams):
            issues.append(f"{rel_source}: malformed Mermaid flowchart structure")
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
