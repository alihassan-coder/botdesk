import uuid
from datetime import datetime

from pydantic import Field, field_validator

from src.schemas.common import ApiModel


class WebhookIn(ApiModel):
    """A new webhook: its name, and what the bot does with each event."""

    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=2000)

    @field_validator("name", "instructions")
    @classmethod
    def _stripped(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Say something here.")
        return value.strip()


class WebhookUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    instructions: str | None = Field(default=None, min_length=1, max_length=2000)
    enabled: bool | None = None


class WebhookOut(ApiModel):
    """A webhook as everyone in the organization sees it: never its secret."""

    id: uuid.UUID
    bot_id: uuid.UUID
    name: str
    instructions: str
    secret_hint: str  # the URL's last 4 characters, to tell webhooks apart
    enabled: bool
    received: int
    last_received_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime


class WebhookCreatedOut(WebhookOut):
    """Just made (or given a new URL): the URL, shown this once."""

    url: str
