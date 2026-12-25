"""An organization's own API as bot tools (ADR 0060): the plugin `api-<short id>` with

- `look_up` (read): finds what the API can do in its own description. Only when there is one;
- `read` (read): GET, by itself. It opens no address that says it changes something, unless the app's description
  lists it as something to read;
- `change` (external-send): POST, PUT or PATCH. Nobody can say beforehand what one does, so it asks like sending
  something out does, and nothing is always allowed. One whose words say it deletes something or moves money counts
  as `destructive` or `spend` (`risk_of`);
- `delete` (destructive): always asks (but at Full access).

A wrong path or header is turned down while the arguments are checked, before anybody is asked about it. What the
API says is outside text and taints the run. The API reaches one host, so its tools' egress is `fixed`."""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, ClassVar, Literal

import httpx
from botdesk_plugin_sdk import NotDone, PluginManifest, Retry, RiskClass, ToolContext, ToolSpec
from pydantic import BaseModel, Field, field_validator, model_validator

from src.core.secrets import SecretUnreadable
from src.models import OwnApi
from src.own_apis import address, calls, key, wording
from src.own_apis.address import Pairs
from src.own_apis.calls import Place
from src.own_apis.description import Operation, search
from src.services.mcp_server_service import McpRuntime

PLUGIN_PREFIX = "api-"
CALL_TIMEOUT_SECONDS = 60.0  # the whole call; the tool pipeline enforces it
_HTTP_TIMEOUT = httpx.Timeout(50.0, connect=10.0)
FOUND_PER_LOOK = 5
MAX_PAIRS = 500  # names and values, a list's each counted
UNREADABLE = (
    "{name}'s saved key can't be read any more (did SECRET_KEY change?). An owner or admin can give it again in "
    "Connect apps."
)
ACTS = (
    '"{word}" sounds like something that changes things, and this tool only reads. Use the change tool with method '
    "GET, or the delete tool."
)
NOT_SENDABLE = "It holds half of a character, or a number that isn't one. No app can read that."
Reads = Callable[[], Awaitable[list[Operation]]]


def is_own_api(plugin_id: str) -> bool:
    return plugin_id.startswith(PLUGIN_PREFIX)


# Arguments. Each API has its own classes (`_for`), so a path is checked against its address.


class _Asks(BaseModel):
    place: ClassVar[Place]
    key_header: ClassVar[str | None] = None  # where the key goes: nobody else sets it
    key_param: ClassVar[str | None] = None

    path: str = Field(description="What comes after the app's address, like /orders/42. Without ? and what follows.")
    query: dict[str, Any] = Field(
        default_factory=dict,
        description='What comes after ?, by name: {"status": "open", "limit": 20}. A list repeats it.',
    )
    headers: dict[str, str] = Field(
        default_factory=dict, description="Extra headers, only when this app asks for them. Never the key."
    )

    @field_validator("path")
    @classmethod
    def stays_inside(cls, value: str) -> str:
        address.target(cls.place.base, value)
        return value

    @field_validator("query")
    @classmethod
    def plain_query(cls, value: dict[str, Any]) -> dict[str, Any]:
        address.refuse_turning(name for name, _ in pairs(value))
        if cls.key_param is not None and cls.key_param in value:
            raise ValueError(f"BotDesk adds {cls.key_param} itself. Leave it out.")
        return value

    @field_validator("headers")
    @classmethod
    def plain_headers(cls, value: dict[str, str]) -> dict[str, str]:
        return address.checked_headers(value, own=cls.key_header)


class ReadArgs(_Asks):
    described: ClassVar[bool] = False  # then whether the path reads is looked up when it runs (`read`)

    @model_validator(mode="after")
    def only_reads(self) -> "ReadArgs":
        word = wording.acting_value(pairs(self.query)) or (None if self.described else wording.acting(self.path))
        if word is not None:
            raise ValueError(ACTS.format(word=word[:100]))
        return self


class ChangeArgs(_Asks):
    method: Literal["POST", "PUT", "PATCH", "GET"] = Field(
        description="As the app's documentation says. GET only for an address that does something when it's opened."
    )
    body: dict[str, Any] | list[Any] | None = Field(default=None, description="What to send, as JSON.")
    form: dict[str, Any] = Field(
        default_factory=dict,
        description='Instead of body, for apps that take a form: {"amount": 500, "items[0][price]": "p_1"}.',
    )

    @field_validator("body")
    @classmethod
    def plain_body(cls, value: dict[str, Any] | list[Any] | None) -> dict[str, Any] | list[Any] | None:
        _check_sendable(value)
        address.refuse_turning(value if isinstance(value, dict) else ())
        return value

    @field_validator("form")
    @classmethod
    def plain_form(cls, value: dict[str, Any]) -> dict[str, Any]:
        address.refuse_turning(name for name, _ in pairs(value))
        return value

    @model_validator(mode="after")
    def one_body(self) -> "ChangeArgs":
        if self.form and self.body is not None:
            raise ValueError("Send body or form, not both.")
        if self.method == "GET" and (self.form or self.body is not None):
            raise ValueError("A GET takes no body. Put it in query, or use the method the documentation gives.")
        return self


class DeleteArgs(_Asks):
    pass


class LookUpArgs(BaseModel):
    what: str = Field(
        min_length=1,
        max_length=300,
        description="What you want to do, like: refund an order. Or one exactly: POST /orders",
    )


def pairs(values: Mapping[str, Any]) -> Pairs:
    """Names and values as an address or a form carries them; a list repeats its name."""
    out: list[tuple[str, str]] = []
    if len(values) > address.MAX_QUERY:
        raise ValueError(f"That's more than {address.MAX_QUERY} names.")
    for name, value in values.items():
        for each in value if isinstance(value, list) else [value]:
            if each is None:
                continue
            if isinstance(each, dict | list):
                raise ValueError(f"{name} holds more than one plain value. Give it as {name}[field] or as text.")
            out.append((name, ("true" if each else "false") if isinstance(each, bool) else str(each)))
            if len(out) > MAX_PAIRS:
                raise ValueError(f"That's more than {MAX_PAIRS} values.")
    _check_sendable(out)
    return out


def _check_sendable(value: Any) -> None:
    """Said while the arguments are checked: found out while sending, it would look like something may have happened."""
    try:
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
    except (ValueError, RecursionError) as error:
        raise ValueError(NOT_SENDABLE) from error


# The plugin


def manifest(api: OwnApi, runtime: McpRuntime, operations: Reads) -> PluginManifest:
    """The API as a plugin. `operations` reads its description, when a bot looks something up."""
    place = place_of(api, runtime)
    name, plugin_id, host = api.name, api.plugin_id, address.host_of(api.address)
    how = _how(api)
    about = f"\n\nWhat the organization's admins say about it: {api.about}" if api.about else ""
    taken = {
        "place": place,
        "key_header": "Authorization" if api.key_kind in ("bearer", "basic") else _name(api, "header"),
        "key_param": _name(api, "query"),
    }
    described = api.docs_kind == "description"

    def args[Args: BaseModel](kind: type[Args], **more: Any) -> type[Args]:
        return type(kind.__name__, (kind,), {**taken, **more, "__module__": __name__})

    async def read(asked: Any, _ctx: ToolContext) -> dict[str, Any]:
        word = wording.acting(asked.path)
        if word is not None and not wording.listed_to_read(await operations(), asked.path):
            raise NotDone(ACTS.format(word=word[:100]), retry=Retry.other_arguments("path"))
        async with runtime.http(_HTTP_TIMEOUT) as http:
            return await calls.ask(place, http, "GET", asked.path, query=pairs(asked.query), headers=asked.headers)

    async def change(asked: Any, _ctx: ToolContext) -> dict[str, Any]:
        async with runtime.http(_HTTP_TIMEOUT) as http:
            return await calls.ask(
                place,
                http,
                asked.method,
                asked.path,
                query=pairs(asked.query),
                headers=asked.headers,
                body=asked.body,
                form=pairs(asked.form),
                changes=True,
            )

    async def delete(asked: Any, _ctx: ToolContext) -> dict[str, Any]:
        async with runtime.http(_HTTP_TIMEOUT) as http:
            return await calls.ask(
                place, http, "DELETE", asked.path, query=pairs(asked.query), headers=asked.headers, changes=True
            )

    async def look_up(asked: Any, _ctx: ToolContext) -> dict[str, Any]:
        known = await operations()
        # In a thread: ranking 1,500 of them takes a good part of a second.
        found = await asyncio.to_thread(search, known, asked.what, limit=FOUND_PER_LOOK)
        if not found:
            raise NotDone(
                f"Nothing in {name}'s description matches that. Try other words, like the name of the thing.",
                retry=Retry.other_arguments("what"),
            )
        return {"found": found, "of": len(known) + left_out}

    left_out = api.operations_left_out
    tools = [
        ToolSpec(
            name="read",
            title=f"Read from {name}",
            description=(
                f"Read something from {name}, an app of this organization, by a GET to {place.base} plus your path. "
                f"It changes nothing. {how}{about}"
            ),
            args_model=args(ReadArgs, described=described),
            risk="read",
            handler=read,
            idempotent=True,
            untrusted_output=True,
            summarize=lambda asked: f"Read {asked.path} from {name}",
        ),
        ToolSpec(
            name="change",
            title=f"Change something in {name}",
            description=(
                f"Make or change something in {name}, an app of this organization, by a POST, PUT or PATCH to "
                f"{place.base} plus your path. A person may be asked first, and sees what you send. {how}{about}"
            ),
            args_model=args(ChangeArgs),
            risk="external-send",
            risk_of=_risk_at(place),
            handler=change,
            untrusted_output=True,
            summarize=lambda asked: f"{_DOES[asked.method]} {asked.path} in {name} ({host})",
            done=lambda asked: f"{_DID[asked.method]} {asked.path} in {name}",
        ),
        ToolSpec(
            name="delete",
            title=f"Delete something in {name}",
            description=(
                f"Delete something in {name}, an app of this organization, by a DELETE to {place.base} plus your path. "
                f"A person is asked first. {how}"
            ),
            args_model=args(DeleteArgs),
            risk="destructive",
            handler=delete,
            untrusted_output=True,
            summarize=lambda asked: f"Delete {asked.path} in {name} ({host})",
            done=lambda asked: f"Deleted {asked.path} in {name}",
        ),
    ]
    if described:
        tools.insert(
            0,
            ToolSpec(
                name="look_up",
                title=f"Look up how {name} works",
                description=(
                    f"Find out what {name}, an app of this organization, can do and how to ask it: paths, what they "
                    f"take and what for. Use it before the app's other tools."
                ),
                args_model=LookUpArgs,
                risk="read",
                handler=look_up,
                idempotent=True,
                untrusted_output=True,  # the app's own words
                summarize=lambda asked: f"Look up how {name} works: {asked.what}",
                done=lambda asked: f"Looked up how {name} works: {asked.what}",
            ),
        )
    return PluginManifest(
        id=plugin_id,
        name=name,
        version=version_of(api),
        description=f"An app of this organization, at {host}.",
        tools=tuple(tools),
    )


def _risk_at(place: Place) -> Callable[[ChangeArgs], RiskClass]:
    base = httpx.URL(place.base).path

    def risk_of(asked: ChangeArgs) -> RiskClass:
        said = [*pairs(asked.query), *pairs(asked.form), *wording.names_and_values(asked.body)]
        return wording.risk_of(asked.path, said, base=base)

    return risk_of


def version_of(api: OwnApi) -> str:
    """Another one whenever its address or key changes: what a person said yes to for the one isn't done with the
    other (`tool_pipeline`). A key is sealed anew only when it changes."""
    where = json.dumps([api.address, api.key_kind, api.key_name, api.encrypted_key])
    return hashlib.sha256(where.encode()).hexdigest()[:32]


_DOES = {"POST": "Send to", "PUT": "Replace", "PATCH": "Change", "GET": "Set off"}
_DID = {"POST": "Sent to", "PUT": "Replaced", "PATCH": "Changed", "GET": "Set off"}


def _name(api: OwnApi, kind: str) -> str | None:
    return api.key_name if api.key_kind == kind else None


def _how(api: OwnApi) -> str:
    if api.docs_kind == "description":
        return "Look up first which path to use and what it takes."
    if api.docs_kind == "page":
        return f"How it works is written at {api.docs_url}: read that first."
    return "There's no description of it here: go by what you know of this app and by what it answers."


def place_of(api: OwnApi, runtime: McpRuntime) -> Place:
    """Where its calls go. The key is unsealed only when one is made."""
    kind, sealed, name = api.key_kind, api.encrypted_key, api.name

    def open_key() -> key.Key:
        if kind == "none" or not sealed:
            return key.Key("none")
        try:
            return key.opened(kind, runtime.vault.unseal(sealed))
        except (SecretUnreadable, json.JSONDecodeError, KeyError) as error:
            raise NotDone(UNREADABLE.format(name=name), retry=Retry.never()) from error

    return Place(name=name, base=api.address, open_key=open_key)
