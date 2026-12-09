"""Versioned prompt files and their name/version lookup interface."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_BRACED_VALUE = re.compile(r"\{([^{}]*)\}")
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_VERSION = re.compile(r"v([0-9]+)\Z")

# A prompt is promoted only after a paired evaluation supports it. Until then, shipped v2
# files remain explicitly selectable while live Runs retain the accepted v1 behavior.
DEFAULT_PROMPT_VERSIONS: dict[str, str] = {
    "explain": "v1",
    "interpret": "v1",
    "shortlist-reasons": "v1",
    "shortlist-curation": "v1",
    "retrospective": "v1",
}


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    model_parameters: dict[str, Any]
    user_template: str
    system_template: str
    grounding_retry_template: str
    placeholders: tuple[str, ...]

    def render(self, values: dict[str, str]) -> tuple[str, str]:
        missing = sorted(set(self.placeholders) - values.keys())
        if missing:
            raise ValueError(f"missing template value(s): {', '.join(missing)}")

        def substitute(template: str) -> str:
            return _PLACEHOLDER.sub(lambda match: values[match.group(1)], template)

        return substitute(self.user_template), substitute(self.system_template)


def prompt_identity(
    name: str, version: str | None = None, *, prompt_root: Path | None = None
) -> tuple[str, str]:
    """Resolve a prompt selection to its canonical name and stored version."""
    prompt = load_prompt(name, version, prompt_root=prompt_root)
    return prompt.name, prompt.version


def load_prompt(
    name: str, version: str | None = None, *, prompt_root: Path | None = None
) -> Prompt:
    """Load a named version, defaulting to its evaluated promotion or newest available file."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"unknown prompt name {name!r}")
    prompt_dir = (prompt_root or Path(str(files("fpl_agent").joinpath("prompt_files")))) / name
    if not prompt_dir.is_dir():
        raise ValueError(f"unknown prompt name {name!r}")
    candidates = sorted(
        (path for path in prompt_dir.glob("*.toml") if _VERSION.fullmatch(path.stem)),
        key=lambda path: int(_VERSION.fullmatch(path.stem).group(1)),  # type: ignore[union-attr]
    )
    selected_version = (
        _normalize_version(name, version) if version else DEFAULT_PROMPT_VERSIONS.get(name)
    )
    selected = next((p for p in candidates if p.stem == selected_version), None)
    if selected_version and selected is None:
        raise ValueError(f"unknown version {version!r} for prompt {name!r}")
    if selected is None and candidates:
        selected = candidates[-1]
    if selected is None:
        raise ValueError(f"prompt {name!r} has no version files")

    raw = tomllib.loads(selected.read_text(encoding="utf-8"))
    prompt = _parse_prompt(raw, expected_name=name, expected_version=selected.stem)
    return prompt


def _normalize_version(name: str, version: str) -> str:
    if version.startswith(f"{name}-"):
        version = version[len(name) + 1 :]
    return version


def _parse_prompt(raw: dict[str, Any], *, expected_name: str, expected_version: str) -> Prompt:
    name, version = raw.get("name"), raw.get("version")
    if name != expected_name or version != expected_version:
        raise ValueError(f"prompt metadata mismatch for {expected_name}/{expected_version}")
    parameters = raw.get("model_parameters")
    placeholders = raw.get("placeholders")
    user_template, system_template = raw.get("template"), raw.get("system_template")
    retry_template = raw.get("grounding_retry_template")
    if not isinstance(parameters, dict):
        raise ValueError(f"prompt {name!r} must declare model_parameters")
    if not isinstance(placeholders, list) or any(not isinstance(x, str) for x in placeholders):
        raise ValueError(f"prompt {name!r} must declare its placeholders")
    if (
        not isinstance(user_template, str)
        or not isinstance(system_template, str)
        or not isinstance(retry_template, str)
    ):
        raise ValueError(
            f"prompt {name!r} must declare template, system_template and retry template"
        )
    declared = set(placeholders)
    all_templates = (user_template, system_template, retry_template)
    for template in all_templates:
        matches = _BRACED_VALUE.findall(template)
        invalid = [value for value in matches if not re.fullmatch(r"[a-z][a-z0-9_]*", value)]
        remainder = _BRACED_VALUE.sub("", template)
        if invalid or "{" in remainder or "}" in remainder:
            raise ValueError(f"prompt {name!r} has malformed template placeholders")
    found = set(_PLACEHOLDER.findall(user_template)) | set(_PLACEHOLDER.findall(system_template))
    if found != declared:
        raise ValueError(
            f"prompt {name!r} placeholders {sorted(found)} do not match "
            f"declared placeholders {sorted(declared)}"
        )
    if set(_PLACEHOLDER.findall(retry_template)) != {"prompt", "feedback"}:
        raise ValueError(f"prompt {name!r} retry template must contain {{prompt}} and {{feedback}}")
    return Prompt(
        name,
        version,
        parameters,
        user_template,
        system_template,
        retry_template,
        tuple(placeholders),
    )
