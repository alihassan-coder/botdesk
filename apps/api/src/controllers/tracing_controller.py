"""LangSmith tracing (ADR 0023): any member sees it; owners and admins change it."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.schemas.tracing import TracingIn, TracingOut
from src.services import tracing_service
from src.services.credential_vault import CredentialVault


async def get_tracing(db: AsyncSession, access: Access) -> TracingOut:
    return tracing_service.view_of(await tracing_service.find(db, access.org.id))


async def save_tracing(
    db: AsyncSession,
    access: Access,
    body: TracingIn,
    vault: CredentialVault,
    transport: httpx.AsyncBaseTransport | None,
) -> TracingOut:
    access.require_admin()
    row = await tracing_service.save(
        db, org_id=access.org.id, user_id=access.user.id, body=body, vault=vault, transport=transport
    )
    await db.commit()
    return tracing_service.view_of(row)


async def remove_tracing(db: AsyncSession, access: Access) -> None:
    """Forget the key: nothing more is traced. What LangSmith already has stays there."""
    access.require_admin()
    row = await tracing_service.find(db, access.org.id)
    if row is not None:
        await db.delete(row)
        await db.commit()
