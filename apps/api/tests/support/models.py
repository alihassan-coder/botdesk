"""Scripted chat models for tests: they answer by plan, not by thinking, so a test can drive a real
run step by step and read what each model call was offered."""

import uuid
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from pydantic import Field

from src.runtime.chat_model import StandInModel
from src.runtime.graph.limit_stop import TOOLS_OFF


class PlannedModel(StandInModel):
    """Makes the tool calls in `plan` (one per step, as `(model tool name, args)`; args that depend on what it
    read are a function of the messages), then answers. Told
    its tools are off (the run reached its limit), it says what it has; continued, it goes on with its plan.
    Records the tools each call was offered and the prompts it read."""

    plan: list[tuple[str, dict[str, Any] | Callable[[list[BaseMessage]], dict[str, Any]]]] = Field(default_factory=list)
    offered: list[list[str]] = Field(default_factory=list)
    prompts: list[list[BaseMessage]] = Field(default_factory=list)

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: str | None = None, **kwargs: Any) -> Any:
        self.offered.append([tool["function"]["name"] for tool in tools])
        return self

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        self.prompts.append(messages)
        if TOOLS_OFF in str(messages[-1].content):
            return "This is what I have so far.", None
        last_person = max(
            i for i, m in enumerate(messages) if isinstance(m, HumanMessage) and "[BotDesk]" not in str(m.content)
        )
        step = sum(1 for m in messages[last_person:] if isinstance(m, ToolMessage))
        if step < len(self.plan):
            name, given = self.plan[step]
            args = given(messages) if callable(given) else given
            return "", {"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:12]}"}
        return "Done.", None
