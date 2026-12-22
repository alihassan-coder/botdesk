"""Reading messages the API returned."""

from typing import Any


def text_of(message: dict[str, Any]) -> str:
    """A message's words, whatever cards stand above them and whatever receipt below."""
    return "\n".join(part["text"] for part in message["parts"] if part["type"] == "text")
