from __future__ import annotations

import json
from collections.abc import Callable

from langchain_core.messages import HumanMessage, SystemMessage
from support import FakeBackend, fake, snap  # noqa: F401

from fpl_agent.llm.backends import BackendResult
from fpl_agent.llm.chat_model import RouterChatModel
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig


def test_router_is_a_langchain_chat_model(fake: Callable[..., FakeBackend]) -> None:
    b = fake("claude", [BackendResult(json.dumps({"n": 1}), 4, 2)])
    router = Router(
        {"claude": b}, RouterConfig(nodes={"explain": NodeConfig((ProviderChoice("claude", "m"),))})
    )
    model = RouterChatModel(
        router=router,
        node="explain",
        prompt_version="explain@1",
        response_schema={"type": "object", "properties": {"n": {"type": "integer"}}},
    )
    out = model.invoke([SystemMessage("be brief"), HumanMessage("hello")])
    assert json.loads(str(out.content)) == {"n": 1}
    assert b.calls[0]["system"] == "be brief" and b.calls[0]["prompt"] == "hello"
    assert out.usage_metadata is not None and out.usage_metadata["input_tokens"] == 4
