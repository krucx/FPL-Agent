from __future__ import annotations

import pytest

from fpl_agent.llm.config import config_from_dict
from fpl_agent.llm.router import ProviderChoice


def test_per_node_providers_and_caps_from_config() -> None:
    cfg = config_from_dict(
        {
            "call_cap": 8,
            "nodes": {
                "interpret": [{"provider": "claude", "model": "sonnet"}, {"provider": "codex"}],
            },
        }
    )
    assert cfg.call_cap == 8 and cfg.retry_cap == 3
    assert cfg.nodes["interpret"].providers == (
        ProviderChoice("claude", "sonnet"),
        ProviderChoice("codex", None),
    )


def test_node_without_providers_is_rejected() -> None:
    with pytest.raises(ValueError):
        config_from_dict({"nodes": {"explain": []}})
