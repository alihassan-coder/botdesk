from typing import Literal

from src.schemas.common import ApiModel

# app: the app does it and nothing is sent; task: sent as a message, and the bot does it;
# direct: sent as a message that the API acts on itself, and no bot replies (/new).
SlashCommandKind = Literal["app", "task", "direct"]


class SlashCommandOut(ApiModel):
    """A slash command the chat box offers when you type `/`. `app`: the app does it and sends
    nothing; `task`: sent as your message, and the bot does it; `direct`: sent, and BotDesk does it
    with no bot replying. `argsHint`: an example of the words
    after the name (empty: it takes none)."""

    name: str
    title: str
    description: str
    kind: SlashCommandKind
    args_hint: str
