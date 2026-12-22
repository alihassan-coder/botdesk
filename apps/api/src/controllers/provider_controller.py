"""Handles Models & keys requests. Everyone in the organization sees the providers and models;
owners and admins add, replace, test and remove the organization's keys. Every member manages
their own keys ("My keys", built-in providers only): only they see them (last 4 characters), and
they serve only runs that member is the requester of.

Calls to providers can take seconds, so every handler here ends its database transaction
(`db.commit()`, which also returns the connection to the pool) before calling out, and opens a
short new one afterwards to save the result.
"""

import uuid
from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import AppError, BadRequest, NotFound
from src.core.secrets import SecretBox
from src.model_providers import ProviderError
from src.model_providers.problems import BAD_KEY
from src.models import ProviderCredential
from src.models.desktop import DESKTOP_PROVIDER, DESKTOP_PROVIDER_NAME
from src.schemas.provider import (
    DefaultModelOut,
    ModelListOut,
    ModelOut,
    ProviderKeyIn,
    ProviderOut,
    ProviderProblem,
    ProviderTestOut,
)
from src.services import default_model, desktop_service, key_check, organization_service, provider_service
from src.services.model_catalog import ModelCatalog

# What OrgAccess says to someone who isn't a member (so it tells them nothing more).
NOT_A_MEMBER = "Organization not found."


async def list_providers(db: AsyncSession, access: Access, settings: Settings) -> list[ProviderOut]:
    """Then, for a member with a linked desktop, "On your computer": their own local agents (ADR 0033)."""
    credentials = await provider_service.list_credentials(db, access.org.id)
    views = provider_service.provider_views(credentials, settings)
    if await desktop_service.has_desktop(db, access.user.id):
        views.append(
            ProviderOut(
                id=DESKTOP_PROVIDER,
                kind="desktop",
                name=DESKTOP_PROVIDER_NAME,
                hint="Your own AI tools (Claude Code, Codex…), through the BotDesk desktop app.",
                connected=True,
                source="member",
            )
        )
    return views


async def save_key(
    db: AsyncSession,
    access: Access,
    provider_id: str,
    body: ProviderKeyIn,
    *,
    secrets: SecretBox,
    catalog: ModelCatalog,
) -> ProviderOut:
    """Check the key with a live call to the provider, and save it only if it works."""
    access.require_admin()
    org_id, user_id = access.org.id, access.user.id
    target = provider_service.parse_target(provider_id)
    existing = await provider_service.find_credential(db, org_id, target)
    if target.custom_id and existing is None:
        raise NotFound(provider_service.NOT_CONNECTED)
    draft = provider_service.draft_connection(target, body, existing, secrets)
    await db.commit()  # nothing held open while the provider answers

    try:
        models = await catalog.check(draft)
    except ProviderError as error:
        raise BadRequest(key_check.why_it_failed(draft, error)) from error

    credential = await provider_service.save_credential(
        db, org_id=org_id, user_id=user_id, connection=draft, secrets=secrets, verified_at=utcnow()
    )
    await db.commit()
    catalog.remember(org_id, draft, models)  # the next model list is instant
    return provider_service.view_of(credential)


async def test_key(
    db: AsyncSession, access: Access, provider_id: str, *, secrets: SecretBox, catalog: ModelCatalog
) -> ProviderTestOut:
    access.require_admin()
    target = provider_service.parse_target(provider_id)
    return await _test(db, access.org.id, target, member_id=None, secrets=secrets, catalog=catalog)


async def _test(
    db: AsyncSession,
    org_id: uuid.UUID,
    target: provider_service.Target,
    *,
    member_id: uuid.UUID | None,
    secrets: SecretBox,
    catalog: ModelCatalog,
) -> ProviderTestOut:
    """Check a saved key (the organization's, or `member_id`'s own) with a live call, and save how it went,
    unless the provider only couldn't say (it's down): then the key stays what it was, since bots without a
    model of their own leave a key that failed."""
    credential = await provider_service.find_credential(db, org_id, target, member_id=member_id)
    if credential is None:
        raise NotFound(provider_service.NOT_CONNECTED)
    credential_id = credential.id
    await db.commit()
    problem, key_is_bad = await _check(catalog, org_id, credential, secrets)

    if problem is None or key_is_bad:
        saved = await provider_service.record_check(db, credential_id, ok=problem is None)
    else:
        saved = await db.get(ProviderCredential, credential_id, populate_existing=True)
    await db.commit()
    if saved is None:
        raise NotFound(provider_service.NOT_CONNECTED)
    return ProviderTestOut(ok=problem is None, error=problem, provider=provider_service.view_of(saved))


async def _check(
    catalog: ModelCatalog, org_id: uuid.UUID, credential: ProviderCredential, secrets: SecretBox
) -> tuple[str | None, bool]:
    """(None, False) when the saved key works; otherwise what's wrong, ready to show, and whether it's the
    key (or its account) rather than the provider."""
    try:
        connection = provider_service.connection_of(credential, secrets)
    except ProviderError as error:  # the saved key can't be read
        return f"That key didn't work: {error}", True
    try:
        catalog.remember(org_id, connection, await catalog.check(connection))
    except ProviderError as error:
        return key_check.why_it_failed(connection, error), error.code in BAD_KEY
    except AppError as error:  # e.g. the custom server's address isn't allowed any more
        return error.message, False
    return None, False


async def remove_key(db: AsyncSession, access: Access, provider_id: str, *, catalog: ModelCatalog) -> None:
    access.require_admin()
    target = provider_service.parse_target(provider_id)
    await provider_service.delete_credential(db, access.org.id, target)
    await db.commit()
    catalog.forget(access.org.id, provider_id)


async def list_models(
    db: AsyncSession,
    access: Access,
    *,
    provider: str | None,
    refresh: bool,
    settings: Settings,
    secrets: SecretBox,
    catalog: ModelCatalog,
) -> ModelListOut:
    """The organization's providers' models, then the caller's own ready local agents' models (ADR 0033): a
    member's desktop serves only their own runs, so nobody else sees them."""
    org_id = access.org.id
    connections, unreadable = await provider_service.connections(
        db, org_id, settings, secrets, member_id=access.user.id
    )
    local = await desktop_service.ready_models(db, access.user.id) if provider in (None, DESKTOP_PROVIDER) else []
    choices = await default_model.choices_for(db, settings, secrets, org_id, access.user.id)
    await db.commit()
    if provider:
        connections = [c for c in connections if c.provider_id == provider]
        unreadable = {p: message for p, message in unreadable.items() if p == provider}
    result = await catalog.merged(org_id, connections, refresh=refresh)
    result.errors.extend(ProviderProblem(provider=p, message=message) for p, message in unreadable.items())
    result.models.extend(ModelOut(id=ready.model.id, provider=DESKTOP_PROVIDER, name=ready.name) for ready in local)
    if default := await default_model.pick(org_id, choices, catalog):
        result.default = DefaultModelOut(id=default.id, name=default.name, source=default.source)
    return result


# My keys: a member's own, for the runs they're the requester of. Any member; nobody sees another's,
# owners and admins included.


async def list_my_keys(db: AsyncSession, access: Access) -> list[ProviderOut]:
    credentials = await provider_service.list_credentials(db, access.org.id, member_id=access.user.id)
    return provider_service.member_views(credentials)


async def save_my_key(
    db: AsyncSession,
    access: Access,
    provider_id: str,
    body: ProviderKeyIn,
    *,
    secrets: SecretBox,
    catalog: ModelCatalog,
) -> ProviderOut:
    """Checked with a live call first, like the organization's keys."""
    org_id, user_id = access.org.id, access.user.id
    target = provider_service.member_target(provider_id)
    draft = provider_service.draft_connection(target, body, None, secrets)
    await db.commit()  # nothing held open while the provider answers

    try:
        models = await catalog.check(draft)
    except ProviderError as error:
        raise BadRequest(key_check.why_it_failed(draft, error)) from error

    # Still a member? They may have been removed while the provider answered (removing them waits
    # for this transaction now, and takes the key with them).
    if not await organization_service.lock_membership(db, org_id=org_id, user_id=user_id):
        raise NotFound(NOT_A_MEMBER)
    credential = await provider_service.save_credential(
        db, org_id=org_id, user_id=user_id, member_id=user_id, connection=draft, secrets=secrets, verified_at=utcnow()
    )
    await db.commit()
    # Your next model list is instant (cached apart from the organization's).
    catalog.remember(org_id, replace(draft, source="member", credential_id=credential.id), models)
    return provider_service.view_of(credential)


async def test_my_key(
    db: AsyncSession, access: Access, provider_id: str, *, secrets: SecretBox, catalog: ModelCatalog
) -> ProviderTestOut:
    """Like the organization's Test, on your own key only: anyone else's is never found (404)."""
    target = provider_service.member_target(provider_id)
    return await _test(db, access.org.id, target, member_id=access.user.id, secrets=secrets, catalog=catalog)


async def remove_my_key(db: AsyncSession, access: Access, provider_id: str, *, catalog: ModelCatalog) -> None:
    target = provider_service.member_target(provider_id)
    removed = await provider_service.delete_credential(db, access.org.id, target, member_id=access.user.id)
    await db.commit()
    catalog.forget(access.org.id, provider_id, member_key=removed)
