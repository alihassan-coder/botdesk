"""What a local agent is asked (ADR 0033, the local agents contract's "The prompt").

A local agent works in a folder on a member's computer and keeps its own session, so it gets the chat as
plain text: the last `HISTORY_MESSAGES` messages, oldest first, each as `[Name] text` (a bot's as
`[@handle]`), cut from the oldest end to fit `PROMPT_CHARS`, then one closing paragraph saying who it is.
When the turn continues the agent's session, it gets only the messages after the previous turn's trigger
(it has read the rest already). The bot's instructions go to the agent separately, as they are.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

PROMPT_CHARS = 100_000
HISTORY_MESSAGES = 30
SEPARATOR = "\n\n"
CLOSING = (
    "You are @{handle}, a bot in BotDesk, working in this folder on the member's computer. Answer the last "
    "message. Your final message is posted in the chat as your reply."
)
_NAME_AND_HANDLE = re.compile(r"^(?P<name>.*) \(@(?P<handle>[^()\s]+)\)$")


@dataclass(frozen=True)
class TurnLine:
    """One message as the run read it: its id, who wrote it ("Sara (@sara)", empty when unknown) and its text."""

    message_id: str
    author_type: str  # user | bot
    author: str
    text: str


def speaker(line: TurnLine) -> str:
    """`[Sara]` for a person, `[@reader]` for a bot, `[Someone]` when the chat doesn't say (a routine's
    request, a removed account)."""
    found = _NAME_AND_HANDLE.match(line.author)
    if found is None:
        return "[a bot]" if line.author_type == "bot" else "[Someone]"
    return f"[@{found['handle']}]" if line.author_type == "bot" else f"[{found['name']}]"


def local_turn_prompt(lines: Sequence[TurnLine], *, handle: str, after_message_id: str | None = None) -> str:
    """The prompt for one local turn. `lines` are oldest first, ending with the run's trigger.
    `after_message_id`: the previous turn's trigger, when the agent continues that session (if it isn't
    among `lines`, the whole window goes)."""
    ids = [line.message_id for line in lines]
    if after_message_id is not None and after_message_id in ids:
        lines = lines[ids.index(after_message_id) + 1 :]
    closing = CLOSING.format(handle=handle)
    room = PROMPT_CHARS - len(closing) - len(SEPARATOR)
    messages = [f"{speaker(line)} {line.text}" for line in lines[-HISTORY_MESSAGES:]]
    while len(messages) > 1 and _length(messages) > room:
        messages.pop(0)
    if messages and len(messages[0]) > room:  # one message alone is too long: keep its label and its end
        label = speaker(lines[-1]) + " "
        messages[0] = label + messages[0][-(room - len(label)) :]
    return SEPARATOR.join([*messages, closing])


def _length(messages: list[str]) -> int:
    return sum(len(message) for message in messages) + len(SEPARATOR) * (len(messages) - 1)
