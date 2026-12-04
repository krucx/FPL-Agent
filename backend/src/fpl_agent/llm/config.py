"""Router config: provider chain per node, caps; plain data so it can live in a TOML/JSON file."""

from __future__ import annotations

from typing import Any

from fpl_agent.llm.router import NodeConfig, ProviderChoice, RouterConfig


def config_from_dict(raw: dict[str, Any]) -> RouterConfig:
    nodes: dict[str, NodeConfig] = {}
    for name, chain in raw["nodes"].items():
        if not chain:
            raise ValueError(f"node {name!r} needs at least one provider")
        nodes[name] = NodeConfig(
            tuple(ProviderChoice(c["provider"], c.get("model")) for c in chain)
        )
    return RouterConfig(
        nodes,
        call_cap=raw.get("call_cap", 12),
        retry_cap=raw.get("retry_cap", 3),
    )
