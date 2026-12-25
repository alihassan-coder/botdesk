"""An organization's own APIs as the API shows them (ADR 0060). No response ever carries a key."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from src.own_apis.address import MAX_ADDRESS, base_address, key_header
from src.own_apis.key import KeyKind
from src.schemas.common import ApiModel

MAX_ABOUT = 1000
NEEDS_NAME = {"header": "Give the header's name, like X-API-Key.", "query": "Give the parameter's name, like api_key."}


class OwnApiIn(ApiModel):
    """An app, by the address of its API. `key` left out while editing: the one saved stays, with the name it
    travels under. `docsUrl`: its documentation, best its OpenAPI description; left out, BotDesk looks for one."""

    name: str = Field(min_length=1, max_length=80)
    address: str = Field(min_length=1, max_length=MAX_ADDRESS)
    about: str = Field(default="", max_length=MAX_ABOUT)
    key_kind: KeyKind = "none"
    key_name: str | None = Field(default=None, max_length=100)  # the header, the parameter, or the user name
    key: SecretStr | None = None  # never in a repr, a log line or a validation error
    docs_url: str | None = Field(default=None, max_length=MAX_ADDRESS)

    @field_validator("name")
    @classmethod
    def named(cls, value: str) -> str:
        if not (value := " ".join(value.split())):
            raise ValueError("Give the app a name.")
        return value

    @field_validator("address")
    @classmethod
    def usable(cls, value: str) -> str:
        return base_address(value)

    @field_validator("about")
    @classmethod
    def words(cls, value: str) -> str:
        return value.strip()

    @field_validator("docs_url")
    @classmethod
    def docs(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        base_address(value.partition("?")[0].partition("#")[0])
        return value

    @model_validator(mode="after")
    def whole_key(self) -> "OwnApiIn":
        name = (self.key_name or "").strip()
        secret = self.key.get_secret_value().strip() if self.key else ""
        if len(secret) > 4096 or not secret.isprintable() or not name.isprintable():
            raise ValueError("That doesn't look like a key.")
        if not (secret + name).isascii():
            raise ValueError("A key has only plain letters, digits and signs.")
        if self.key_kind in NEEDS_NAME and not name:
            raise ValueError(NEEDS_NAME[self.key_kind])
        if self.key_kind == "header":
            key_header(name)
        self.key_name = name if self.key_kind in ("header", "query", "basic") and name else None
        self.key = SecretStr(secret) if secret and self.key_kind != "none" else None
        return self


class OwnApiTestIn(OwnApiIn):
    """Ask it once before saving. `apiId`: the one being edited, whose saved key is used when none is given.
    `path`: something that only reads, like /me; left out, its own address."""

    api_id: uuid.UUID | None = None
    path: str = Field(default="", max_length=500)


class OwnApiTestOut(ApiModel):
    outcome: Literal["answered", "key_refused", "error", "no_answer"]
    status: int | None
    message: str


class OwnApiOut(ApiModel):
    id: uuid.UUID
    plugin_id: str  # "api-1a2b3c4d": bind it in a bot's Tools like any plugin
    name: str
    address: str
    about: str
    key_kind: KeyKind
    key_name: str | None  # the header's or the parameter's name; never a user name, which can be the key
    docs_url: str | None
    docs_kind: Literal["none", "description", "page"]
    docs_problem: str | None
    docs_read_at: datetime | None
    operation_count: int  # what bots can look up
    operations_left_out: int
    created_at: datetime
    created_by: uuid.UUID | None
