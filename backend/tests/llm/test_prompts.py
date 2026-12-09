from __future__ import annotations

from pathlib import Path

import pytest

import fpl_agent
from fpl_agent.llm.prompts import load_prompt, prompt_identity


def test_default_prompt_version_renders_the_existing_explanation_verbatim() -> None:
    prompt = load_prompt("explain")

    assert prompt_identity("explain") == ("explain", "v1")
    assert prompt.grounding_retry_template == (
        "{prompt}\n\nYour previous answer was rejected because it was not grounded in the "
        "FPL data:\n{feedback}\nAnswer again using only facts given above."
    )
    assert prompt.render({"facts": "Transfers: none"}) == (
        "Facts:\nTransfers: none",
        "You explain a Fantasy Premier League Plan to its manager in plain English: what changes "
        "and why, then the risks. Use only the facts given; never add a player, club, fixture or "
        "number that is not in them. Keep the summary under 120 words and at most 3 risks. Write "
        "FPL terms in lower case (captain, bench, transfer, hit) except at the start of "
        "a sentence.",
    )


def test_a_prompt_can_remain_on_v1_when_a_newer_version_exists(monkeypatch) -> None:
    import fpl_agent.llm.prompts as prompts

    monkeypatch.setitem(prompts.DEFAULT_PROMPT_VERSIONS, "explain", "v1")

    assert prompt_identity("explain") == ("explain", "v1")


@pytest.mark.parametrize(
    "name,values",
    [
        ("explain", {"facts": "Facts"}),
        ("interpret", {"strategy_text": "safe", "positions": "[]", "named_players": "[]"}),
        ("shortlist-reasons", {"facts": "[]"}),
        ("retrospective", {"comparison_json": "{}"}),
    ],
)
def test_each_prompt_keeps_v1_and_exposes_v2(name: str, values: dict[str, str]) -> None:
    v1 = load_prompt(name, "v1")
    v2 = load_prompt(name, "v2")

    assert v1.version == "v1"
    assert v1.render(values)
    assert v2.version == "v2"
    assert v2.render(values)
    assert load_prompt(name).version == "v1"


def test_other_default_prompts_render_the_existing_inline_text_verbatim() -> None:
    interpret_user, interpret_system = load_prompt("interpret").render(
        {"strategy_text": "Prefer safe picks", "positions": "[]", "named_players": "[]"}
    )
    assert interpret_user == (
        "Strategy text:\nPrefer safe picks\n\nPositions: []\nPlayers named in the text: []"
    )
    assert interpret_system == (
        "You turn a Fantasy Premier League manager's strategy text into solver settings. "
        "Use null for any setting the text does not speak to, and empty lists when it names no "
        "positions or players. Only Lock or Ban a player listed under 'Players named in the text', "
        "using that exact id and name. Never use facts from memory. Settings: risk_aversion "
        "(0 = expected points, higher = avoid doubtful players), hit_margin "
        "(points a Hit must gain "
        "beyond its cost), max_hits (Hits allowed this Gameweek), free_transfer_value (points a "
        "banked free transfer is worth), formation (min and max starters per position id)."
    )
    shortlist_user, shortlist_system = load_prompt("shortlist-reasons").render({"facts": "[]"})
    assert shortlist_user == (
        "Write one short grounded reason per card, in order. Use only these facts: []"
    )
    assert shortlist_system == (
        "Explain each FPL card in one concise sentence. Use only the supplied facts."
    )
    retro_user, retro_system = load_prompt("retrospective").render({"comparison_json": "{}"})
    assert retro_user == "Grounded comparison data:\n{}"
    assert retro_system == (
        "Write a concise review. Use only supplied facts; never add FPL facts or numbers."
    )


def test_unknown_prompt_name_and_version_fail_clearly() -> None:
    with pytest.raises(ValueError, match="unknown prompt name.*missing"):
        load_prompt("missing")
    with pytest.raises(ValueError, match="unknown version.*v99.*explain"):
        load_prompt("explain", "v99")


def test_prompt_rendering_rejects_missing_template_values() -> None:
    prompt = load_prompt("explain")

    with pytest.raises(ValueError, match="missing template value.*facts"):
        prompt.render({})


def test_two_versions_are_selectable_and_comparable_without_code_changes(tmp_path) -> None:
    prompt_dir = tmp_path / "explain"
    prompt_dir.mkdir()
    package_dir = Path(fpl_agent.__file__).parent
    source_path = package_dir / "prompt_files" / "explain" / "v1.toml"
    source_text = source_path.read_text()
    (prompt_dir / "v1.toml").write_text(source_text)
    (prompt_dir / "v2.toml").write_text(
        source_text.replace('version = "v1"', 'version = "v2"').replace(
            'template = "Facts:\\n{facts}"', 'template = "Summary facts:\\n{facts}"'
        )
    )

    assert load_prompt("explain", "v1", prompt_root=tmp_path).render({"facts": "X"})[0] == (
        "Facts:\nX"
    )
    assert load_prompt("explain", "v2", prompt_root=tmp_path).render({"facts": "X"})[0] == (
        "Summary facts:\nX"
    )
    assert prompt_identity("explain", prompt_root=tmp_path) == ("explain", "v1")


def test_malformed_placeholders_and_obvious_secrets_are_rejected(tmp_path) -> None:
    prompt_dir = tmp_path / "broken"
    prompt_dir.mkdir()
    (prompt_dir / "v1.toml").write_text(
        'name="broken"\nversion="v1"\nmodel_parameters={}\n'
        'placeholders=["missing"]\ntemplate="No value"\nsystem_template="No value"\n'
        'grounding_retry_template="{prompt} {feedback}"\n'
    )
    with pytest.raises(ValueError, match="placeholders"):
        load_prompt("broken", prompt_root=tmp_path)

    prompt_root = Path(fpl_agent.__file__).parent / "prompt_files"
    secret_patterns = (
        "sk-",
        "ghp_",
        "ghp-",
        "xoxb-",
        "AIza",
        "AKIA",
        "Bearer ",
        "password =",
        "api_key =",
        "-----BEGIN PRIVATE KEY-----",
    )
    for prompt_file in prompt_root.rglob("*.toml"):
        content = prompt_file.read_text().lower()
        assert not any(pattern.lower() in content for pattern in secret_patterns), prompt_file


def test_shortlist_curation_is_a_versioned_prompt_selected_by_default() -> None:
    prompt = load_prompt("shortlist-curation")
    values = {k: k.upper() for k in ("columns", "strategy", "bets", "lessons", "task", "results")}
    user, system = prompt.render(values)

    assert prompt.version == "v1"
    assert all(v in user for v in values.values())
    assert "no tools" in system and "already in the numbers" in system
