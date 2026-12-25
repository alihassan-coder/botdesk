"""An organization's own APIs (ADR 0060): apps connected by an address and a key.

    api = await add(db, runtime, actor, OwnApiIn(...))      # seals the key, reads or finds its description
    api = await change(db, runtime, actor, api_id, OwnApiIn(...))
    api = await refresh(db, runtime, actor, api_id)         # reads its description again
    said = await try_it(db, runtime, actor, OwnApiTestIn(...))   # one GET, before saving
    await plugins(db, org_id, runtime)                      # as plugins, for the registry (`org_plugins`)

Every member sees them, never a key; owners and admins add, change and remove them. A key stays with the scheme, host
and port it was given for: another one needs the key again. The network is only used with no transaction open."""

import logging
import secrets
import uuid
from collections.abc import Collection
from dataclasses import replace

from botdesk_plugin_sdk import NotDone, PluginError, PluginManifest, validate_manifest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import url_guard
from src.core.database import utcnow
from src.core.errors import BadRequest, Conflict, Forbidden, NotFound
from src.core.url_guard import UnsafeUrl, safe_addresses
from src.models import AuditEntry, BotTool, OwnApi
from src.own_apis import calls
from src.own_apis.address import BadAddress, host_of, same_place, target
from src.own_apis.calls import DocsUnread, Place
from src.own_apis.description import Operation
from src.own_apis.key import Key, sealed
from src.schemas.own_api import OwnApiIn, OwnApiTestIn, OwnApiTestOut
from src.services import own_api_tools
from src.services.connection_service import Actor
from src.services.mcp_server_service import McpRuntime, ToolsTabEntry
from src.services.own_api_tools import is_own_api

logger = logging.getLogger(__name__)

MAX_PER_ORG = 20
NOT_FOUND = "This app doesn't exist."
ADMINS_ONLY = "Only owners and admins can connect, change or remove these apps."
FULL = f"{MAX_PER_ORG} apps are connected this way, the most there can be. Remove one first."
NAME_TAKEN = "There's an app called {name} here already. Give this one another name."
NEEDS_KEY = "Give the key, or choose that it needs none."
KEY_ELSEWHERE = "Give the key again: the one saved was for {host}."
KEY_LOST = "The saved key can't be read any more. Give it again."
CHANGED_MEANWHILE = "Somebody else changed this app a moment ago. Look at it again."
PRIVATE = (
    "That address is on a private network, which this server doesn't allow. "
    "Self-hosting? Set ALLOW_PRIVATE_MCP_URLS=true."
)


# Reading


async def list_apis(db: AsyncSession, org_id: uuid.UUID) -> list[OwnApi]:
    return list(await db.scalars(select(OwnApi).where(OwnApi.org_id == org_id).order_by(OwnApi.created_at)))


async def get_api(db: AsyncSession, org_id: uuid.UUID, api_id: uuid.UUID, *, for_update: bool = False) -> OwnApi:
    query = select(OwnApi).where(OwnApi.org_id == org_id, OwnApi.id == api_id)
    api = await db.scalar(query.with_for_update().execution_options(populate_existing=True) if for_update else query)
    if api is None:
        raise NotFound(NOT_FOUND)
    return api


async def hold(db: AsyncSession, org_id: uuid.UUID, plugin_ids: Collection[str]) -> None:
    """Until this transaction ends, nobody changes or removes these: what is decided by their key stays true. Lock
    order: an app's row first (several in the order of their ids), then the bots' `bot_tools`."""
    short_ids = [each.removeprefix(own_api_tools.PLUGIN_PREFIX) for each in plugin_ids if is_own_api(each)]
    if short_ids:
        theirs = select(OwnApi).where(OwnApi.org_id == org_id, OwnApi.short_id.in_(short_ids)).order_by(OwnApi.id)
        (await db.scalars(theirs.with_for_update(read=True).execution_options(populate_existing=True))).all()


async def plugins(db: AsyncSession, org_id: uuid.UUID, runtime: McpRuntime) -> list[PluginManifest]:
    found: list[PluginManifest] = []
    for api in await list_apis(db, org_id):
        try:
            found.append(validate_manifest(own_api_tools.manifest(api, runtime, _operations_of(api.id, runtime))))
        except PluginError as error:  # one odd row must not break every bot's Tools
            logger.warning("Own API %s skipped: %s", api.id, "; ".join(error.problems))
    return found


def _operations_of(api_id: uuid.UUID, runtime: McpRuntime) -> own_api_tools.Reads:
    async def read() -> list[Operation]:
        if runtime.sessionmaker is None:
            return []
        async with runtime.sessionmaker() as db:
            return list(await db.scalar(select(OwnApi.operations).where(OwnApi.id == api_id)) or [])

    return read


async def tools_tab(db: AsyncSession, org_id: uuid.UUID) -> dict[str, ToolsTabEntry]:
    """{plugin id: entry}, as for MCP servers: one with a key is the organization's account, so only owners and
    admins switch it on for a bot (`mcp_server_service.bind_check`)."""
    return {
        api.plugin_id: ToolsTabEntry(
            plugin_id=api.plugin_id,
            name=api.name,
            description=api.about,
            waiting=0,
            problem=None,
            auth_kind="none" if api.key_kind == "none" else "header",
        )
        for api in await list_apis(db, org_id)
    }


# Changing (owners and admins)


async def add(db: AsyncSession, runtime: McpRuntime, actor: Actor, data: OwnApiIn) -> OwnApi:
    _require_admin(actor)
    if (await db.scalar(select(func.count(OwnApi.id)).where(OwnApi.org_id == actor.org_id)) or 0) >= MAX_PER_ORG:
        raise Conflict(FULL)
    await _check_name(db, actor.org_id, data.name)
    if data.key_kind != "none" and not _gives_a_key(data):
        raise BadRequest(NEEDS_KEY)
    await db.rollback()  # nothing open while its server is asked
    await _check_place(data.address, runtime)
    key = _key(data)
    api = OwnApi(org_id=actor.org_id, short_id=secrets.token_hex(4), created_by=actor.user_id, operations=[])
    _describe(api, data)
    _seal(api, key, runtime)
    await _read_docs(api, data.docs_url, key, runtime)
    db.add(api)
    await _flush(db, data.name)
    _audit(db, actor, "own_api.added", api)
    return api


async def change(db: AsyncSession, runtime: McpRuntime, actor: Actor, api_id: uuid.UUID, data: OwnApiIn) -> OwnApi:
    """Its key stays when none is given, unless the address is now another place. An app that gets its first key is
    the organization's account from then on, which only owners and admins give a bot: every bot loses it, since a
    member may have switched it on."""
    _require_admin(actor)
    before = await get_api(db, actor.org_id, api_id)
    await _check_name(db, actor.org_id, data.name, but=api_id)
    key = _key_after(before, data, runtime)
    same_key = _is_saved(before, key, runtime)
    moved = before.address != data.address
    read_again = moved or before.docs_url != data.docs_url
    db.expunge(before)
    await db.rollback()
    if moved:
        await _check_place(data.address, runtime)
    fresh = OwnApi(org_id=actor.org_id, operations=[])
    _describe(fresh, data)
    if read_again:
        await _read_docs(fresh, data.docs_url, key, runtime)
    api = await get_api(db, actor.org_id, api_id, for_update=True)
    if not same_place(api.address, before.address) or api.encrypted_key != before.encrypted_key:
        raise Conflict(CHANGED_MEANWHILE)
    if api.key_kind == "none" and key.kind != "none":
        await _take_from_bots(db, api)
    _describe(api, data)
    if not same_key:
        _seal(api, key, runtime)
    if read_again:
        _take_docs(api, fresh)
    await _flush(db, data.name)
    _audit(db, actor, "own_api.changed", api)
    if data.key is not None:
        _audit(db, actor, "own_api.key_replaced", api)
    return api


async def refresh(db: AsyncSession, runtime: McpRuntime, actor: Actor, api_id: uuid.UUID) -> OwnApi:
    """Read its description again. One that can't be read just now keeps what bots had, and says why."""
    _require_admin(actor)
    before = await get_api(db, actor.org_id, api_id)
    key = _saved_key(before, runtime)
    db.expunge(before)
    await db.rollback()
    fresh = OwnApi(org_id=actor.org_id, operations=[], name=before.name, address=before.address)
    await _read_docs(fresh, before.docs_url, key, runtime)
    api = await get_api(db, actor.org_id, api_id, for_update=True)
    if (api.address, api.docs_url) != (before.address, before.docs_url):  # what was read is the old app's
        raise Conflict(CHANGED_MEANWHILE)
    if fresh.docs_problem and api.docs_kind != "none":
        api.docs_problem = fresh.docs_problem
    else:
        _take_docs(api, fresh)
    _audit(db, actor, "own_api.refreshed", api)
    return api


async def remove(db: AsyncSession, actor: Actor, api_id: uuid.UUID) -> None:
    """Every bot loses it, and the key is gone for good."""
    _require_admin(actor)
    api = await get_api(db, actor.org_id, api_id, for_update=True)
    await _take_from_bots(db, api)
    _audit(db, actor, "own_api.removed", api)
    await db.delete(api)


async def try_it(db: AsyncSession, runtime: McpRuntime, actor: Actor, data: OwnApiTestIn) -> OwnApiTestOut:
    """One GET before saving, with the key given or (while editing) the saved one."""
    _require_admin(actor)
    if data.api_id is not None:
        key = _key_after(await get_api(db, actor.org_id, data.api_id), data, runtime)
    elif data.key_kind != "none" and not _gives_a_key(data):
        raise BadRequest(NEEDS_KEY)
    else:
        key = _key(data)
    await db.rollback()
    await _check_place(data.address, runtime)
    path = data.path.strip()
    if path:
        try:
            target(data.address, path)
        except BadAddress as error:
            raise BadRequest(str(error)) from error
    async with runtime.http() as http:
        outcome, status, message = await calls.try_it(_place(data.name, data.address, key), http, path)
    return OwnApiTestOut(outcome=outcome, status=status, message=message)


# Its parts


def _require_admin(actor: Actor) -> None:
    if not actor.is_admin:
        raise Forbidden(ADMINS_ONLY)


async def _take_from_bots(db: AsyncSession, api: OwnApi) -> None:
    await db.execute(delete(BotTool).where(BotTool.org_id == api.org_id, BotTool.plugin_id == api.plugin_id))


async def _check_name(db: AsyncSession, org_id: uuid.UUID, name: str, *, but: uuid.UUID | None = None) -> None:
    """Bots and people know it by its name."""
    query = select(OwnApi.id).where(OwnApi.org_id == org_id, func.lower(OwnApi.name) == name.lower())
    if any(found != but for found in await db.scalars(query)):
        raise Conflict(NAME_TAKEN.format(name=name))


async def _flush(db: AsyncSession, name: str) -> None:
    try:
        await db.flush()
    except IntegrityError as error:  # two admins at once
        raise Conflict(NAME_TAKEN.format(name=name)) from error


async def _check_place(address: str, runtime: McpRuntime) -> None:
    """Refuses an address on a private network before anything is saved. Every call is checked again as it connects."""
    network = runtime.network
    try:
        await safe_addresses(host_of(address), allow_private=network.allow_private, resolve=network.resolve)
    except UnsafeUrl as error:
        raise BadRequest(PRIVATE if error.message == url_guard.PRIVATE_NETWORK else error.message) from error


def _gives_a_key(data: OwnApiIn) -> bool:
    """Some apps take their key as the user name, with no password."""
    return data.key is not None or (data.key_kind == "basic" and data.key_name is not None)


def _key(data: OwnApiIn) -> Key:
    if data.key_kind == "none":
        return Key("none")
    return Key(data.key_kind, data.key_name or "", data.key.get_secret_value() if data.key else "")


def _saved_key(api: OwnApi, runtime: McpRuntime) -> Key:
    try:
        return own_api_tools.place_of(api, runtime).open_key()
    except NotDone as error:
        raise BadRequest(KEY_LOST) from error


def _key_after(api: OwnApi, data: OwnApiIn, runtime: McpRuntime) -> Key:
    """The key an edit ends with: the one given, or the saved one, which never goes to another place."""
    here = same_place(api.address, data.address)
    if data.key_kind == "none" or data.key is not None:
        given = _key(data)
        if given.kind == "basic" and not given.name and api.key_kind == "basic" and here:
            return replace(given, name=_saved_key(api, runtime).name)  # a new password for the same user
        return given
    if (api.key_kind == "none" or not here) and _gives_a_key(data):
        return _key(data)
    if api.key_kind == "none":
        raise BadRequest(NEEDS_KEY)
    if not here:
        raise BadRequest(KEY_ELSEWHERE.format(host=host_of(api.address)))
    saved = _saved_key(api, runtime)
    # A user name isn't shown again, so leaving it out keeps it too.
    name = data.key_name or (saved.name if api.key_kind == data.key_kind else "")
    return Key(data.key_kind, name, saved.secret)


def _is_saved(api: OwnApi, key: Key, runtime: McpRuntime) -> bool:
    try:
        return _saved_key(api, runtime) == key
    except BadRequest:  # it can't be read any more
        return False


def _describe(api: OwnApi, data: OwnApiIn) -> None:
    api.name, api.address, api.about = data.name, data.address, data.about


def _seal(api: OwnApi, key: Key, runtime: McpRuntime) -> None:
    api.key_kind = key.kind
    api.key_name = key.name if key.kind in ("header", "query") else None
    api.encrypted_key = None if key.kind == "none" else runtime.vault.seal(sealed(key))


def _place(name: str, address: str, key: Key) -> Place:
    return Place(name=name, base=address, open_key=lambda: key)


async def _read_docs(api: OwnApi, url: str | None, key: Key, runtime: McpRuntime) -> None:
    """Fill in how it works: from the address given, or from where servers usually say it. Not finding it is no
    reason to refuse the app: bots then go by what they know."""
    place = _place(api.name, api.address, key)
    api.docs_url, api.docs_kind, api.docs_problem, api.docs_read_at = url, "none", None, utcnow()
    api.operations, api.operation_count, api.operations_left_out = [], 0, 0
    async with runtime.http() as http:
        try:
            found = await calls.read_docs(place, http, url) if url else await calls.find_docs(place, http)
        except DocsUnread as error:
            api.docs_problem = str(error)
            return
    if found is None:
        return
    api.docs_url, api.docs_kind = found.url, "page"
    if found.description is not None:
        api.docs_kind = "description"
        api.operations = found.description.operations
        api.operation_count = len(found.description.operations)
        api.operations_left_out = found.description.left_out


def _take_docs(api: OwnApi, fresh: OwnApi) -> None:
    api.docs_url, api.docs_kind, api.docs_problem = fresh.docs_url, fresh.docs_kind, fresh.docs_problem
    api.docs_read_at, api.operations = fresh.docs_read_at, fresh.operations
    api.operation_count, api.operations_left_out = fresh.operation_count, fresh.operations_left_out


def _audit(db: AsyncSession, actor: Actor, action: str, api: OwnApi) -> None:
    db.add(
        AuditEntry(
            org_id=actor.org_id,
            actor_user_id=actor.user_id,
            action=action,
            target_kind="own_api",
            target_id=api.id,
            details={"name": api.name, "address": api.address},
        )
    )
