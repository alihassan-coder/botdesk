import uuid

from fastapi import APIRouter, status

from src.api.deps import Db, OrgAccess, Runs
from src.api.keeps_nothing import keeps_nothing
from src.controllers import own_api_controller
from src.schemas.own_api import OwnApiIn, OwnApiOut, OwnApiTestIn, OwnApiTestOut

router = APIRouter(prefix="/orgs/{org_id}/own-apis", tags=["own-apis"])


@router.get("")
async def list_own_apis(access: OrgAccess, db: Db) -> list[OwnApiOut]:
    """The apps this organization connected by the address of their API. Every member may see them; never a key."""
    return await own_api_controller.list_apis(db, access)


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_own_api(body: OwnApiIn, access: OrgAccess, db: Db, runs: Runs) -> OwnApiOut:
    """Owners and admins: connect an app by its API (https, public addresses only). Its OpenAPI description is read
    from `docsUrl`, or looked for. It becomes the plugin `pluginId`, off for every bot until bound."""
    return await own_api_controller.add_api(db, access, body, runs.mcp)


@router.post("/test")
@keeps_nothing
async def try_own_api(body: OwnApiTestIn, access: OrgAccess, db: Db, runs: Runs) -> OwnApiTestOut:
    """Owners and admins: ask it once (a GET) before saving, and say what came of it. Saves nothing."""
    return await own_api_controller.try_api(db, access, body, runs.mcp)


@router.put("/{api_id}")
async def change_own_api(api_id: uuid.UUID, body: OwnApiIn, access: OrgAccess, db: Db, runs: Runs) -> OwnApiOut:
    """Owners and admins: change it. Without `key` the saved one stays, unless the address is another place (400)."""
    return await own_api_controller.change_api(db, access, api_id, body, runs.mcp)


@router.post("/{api_id}/refresh")
async def refresh_own_api(api_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> OwnApiOut:
    """Owners and admins: read its description again."""
    return await own_api_controller.refresh_api(db, access, api_id, runs.mcp)


@router.delete("/{api_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_own_api(api_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """Owners and admins: remove it with its key. Every bot loses it."""
    await own_api_controller.remove_api(db, access, api_id)
