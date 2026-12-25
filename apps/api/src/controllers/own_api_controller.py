"""Handles requests about an organization's own APIs (ADR 0060). Every member may see them; only owners and admins
connect, change, try or remove them."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.models import OwnApi
from src.schemas.own_api import OwnApiIn, OwnApiOut, OwnApiTestIn, OwnApiTestOut
from src.services import own_api_service
from src.services.connection_service import Actor
from src.services.mcp_server_service import McpRuntime


def _actor(access: Access) -> Actor:
    return Actor(org_id=access.org.id, user_id=access.user.id, role=access.role)


def _out(api: OwnApi) -> OwnApiOut:
    return OwnApiOut.model_validate(api)


async def list_apis(db: AsyncSession, access: Access) -> list[OwnApiOut]:
    return [_out(api) for api in await own_api_service.list_apis(db, access.org.id)]


async def add_api(db: AsyncSession, access: Access, body: OwnApiIn, runtime: McpRuntime) -> OwnApiOut:
    api = await own_api_service.add(db, runtime, _actor(access), body)
    await db.commit()
    return _out(api)


async def change_api(
    db: AsyncSession, access: Access, api_id: uuid.UUID, body: OwnApiIn, runtime: McpRuntime
) -> OwnApiOut:
    api = await own_api_service.change(db, runtime, _actor(access), api_id, body)
    await db.commit()
    return _out(api)


async def refresh_api(db: AsyncSession, access: Access, api_id: uuid.UUID, runtime: McpRuntime) -> OwnApiOut:
    api = await own_api_service.refresh(db, runtime, _actor(access), api_id)
    await db.commit()
    return _out(api)


async def try_api(db: AsyncSession, access: Access, body: OwnApiTestIn, runtime: McpRuntime) -> OwnApiTestOut:
    return await own_api_service.try_it(db, runtime, _actor(access), body)


async def remove_api(db: AsyncSession, access: Access, api_id: uuid.UUID) -> None:
    await own_api_service.remove(db, _actor(access), api_id)
    await db.commit()
