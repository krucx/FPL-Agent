import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "backend/scripts/check_workflow_docs.py"
SPEC = importlib.util.spec_from_file_location("workflow_docs_check", CHECKER)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
check = MODULE.check


def test_workflow_docs_have_live_links_and_known_prompts() -> None:
    assert check(ROOT) == []


def test_checker_rejects_dead_links_and_unknown_prompt_names(tmp_path: Path) -> None:
    (tmp_path / "docs/workflows").mkdir(parents=True)
    (tmp_path / "docs/workflows/example.md").write_text(
        "[missing](../missing.md)\n\nPrompt: `unknown@v1`.\n\n"
        "```mermaid\nflowchart LR\n  A[Start] --> B[Finish]\n```\n",
        encoding="utf-8",
    )
    assert check(tmp_path) == [
        "docs/workflows/example.md: dead link ../missing.md",
        "docs/workflows/example.md: unknown prompt unknown@v1",
    ]


def test_checker_requires_structurally_valid_mermaid(tmp_path: Path) -> None:
    docs = tmp_path / "docs/workflows"
    docs.mkdir(parents=True)
    (docs / "missing.md").write_text("# Missing diagram\n", encoding="utf-8")
    (docs / "malformed.md").write_text(
        "```mermaid\nflowchart LR\n  A[Start] => B[Finish]\n```\n",
        encoding="utf-8",
    )
    assert check(tmp_path) == [
        "docs/workflows/malformed.md: malformed Mermaid flowchart structure",
        "docs/workflows/missing.md: missing Mermaid diagram",
    ]
