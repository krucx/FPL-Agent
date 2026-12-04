"""LangChain-compatible face of the router: a chat model bound to one node."""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult

from fpl_agent.llm.router import Router


class RouterChatModel(BaseChatModel):
    router: Router
    node: str
    prompt_version: str
    response_schema: dict[str, Any] | None = None

    model_config = {"arbitrary_types_allowed": True}

    @property
    def _llm_type(self) -> str:
        return "fpl-router"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        system = "\n".join(str(m.content) for m in messages if isinstance(m, SystemMessage))
        prompt = "\n\n".join(str(m.content) for m in messages if not isinstance(m, SystemMessage))
        res = self.router.call(
            self.node,
            prompt,
            prompt_version=self.prompt_version,
            system=system or None,
            schema=self.response_schema,
        )
        rec = self.router.records[-1]
        usage: UsageMetadata | None = None
        if rec.input_tokens is not None and rec.output_tokens is not None:
            usage = UsageMetadata(
                input_tokens=rec.input_tokens,
                output_tokens=rec.output_tokens,
                total_tokens=rec.input_tokens + rec.output_tokens,
            )
        msg = AIMessage(content=res.text, usage_metadata=usage)
        return ChatResult(generations=[ChatGeneration(message=msg)])
