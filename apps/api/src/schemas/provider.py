"""Model providers, their keys and their live model lists, as JSON (camelCase).

No response ever carries a key: only `keyHint`, its last 4 characters.
"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from src.model_providers import ProviderKind
from src.schemas.common import ApiModel


class ProviderOut(ApiModel):
    id: str  # "anthropic" … or "custom-<uuid>", or "desktop" (the member's own local agents, ADR 0033)
    kind: ProviderKind | Literal["desktop"]
    name: str  # the label, for a custom server
    hint: str
    connected: bool
    # Where the key comes from: this organization (Settings), your own key ("Your keys"), or the
    # server's environment.
    source: Literal["org", "member", "env"] | None = None
    key_hint: str | None = None
    status: Literal["ok", "invalid"] | None = None
    last_verified_at: datetime | None = None
    base_url: str | None = None
    # Where to make a key, without "https://" ("platform.openai.com/api-keys"); null for a custom server.
    keys_page: str | None = None
    # Whether bots can search the web with this provider's key alone (`web.search`, ADR 0038). When no
    # connected provider can, they need Brave Search in Connect apps.
    searches_web: bool = False


class ProviderKeyIn(ApiModel):
    """Add or replace a key. Custom servers also need a base URL (and a name, the first time);
    their key is optional, since local servers like Ollama take none.

    Editing a custom server: an empty `apiKey` keeps the saved key, as long as the base URL is
    the same. A saved key is never sent to a new address, so changing the URL needs the key
    again, or `noKey: true` to save the server without one."""

    api_key: str = Field(default="", max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    label: str | None = Field(default=None, max_length=80)
    no_key: bool = False


class ProviderTestOut(ApiModel):
    ok: bool
    error: str | None = None
    provider: ProviderOut


class PricingOut(ApiModel):
    input_per_mtok: float
    output_per_mtok: float


class ModelOut(ApiModel):
    id: str  # "provider:model", what a bot's modelId takes
    provider: str
    name: str
    context_window: int | None = None
    pricing: PricingOut | None = None
    # Whether it reads images; null when nobody says (custom servers, local agents).
    vision: bool | None = None


class ProviderProblem(ApiModel):
    provider: str
    message: str


class DefaultModelOut(ApiModel):
    """What a bot without a model of its own uses today, when you ask it (ADR 0046)."""

    id: str
    name: str
    # Chosen for the organization, picked by BotDesk from what's connected, or your own AI tool
    # because the organization has no key.
    source: Literal["organization", "picked", "your_plan"]


class ModelListOut(ApiModel):
    """Models of every connected provider that answered; the ones that didn't are in `errors`."""

    models: list[ModelOut]
    errors: list[ProviderProblem]
    # null: nothing to use yet, so such a bot can't answer you.
    default: DefaultModelOut | None = None
