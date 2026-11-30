from fastapi import APIRouter, status

from src.api.deps import Db, OrgAccess, Outbound, Vault
from src.controllers import tracing_controller
from src.schemas.tracing import TracingIn, TracingOut

router = APIRouter(prefix="/orgs/{org_id}/tracing", tags=["tracing"])


@router.get("")
async def get_tracing(access: OrgAccess, db: Db) -> TracingOut:
    """The organization's LangSmith tracing: whether it's on, where traces go, the key's last 4 characters."""
    return await tracing_controller.get_tracing(db, access)


@router.put("")
async def save_tracing(body: TracingIn, access: OrgAccess, db: Db, vault: Vault, outbound: Outbound) -> TracingOut:
    """Set or change it (owners and admins). A new key is checked live with LangSmith first."""
    return await tracing_controller.save_tracing(db, access, body, vault, outbound)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def remove_tracing(access: OrgAccess, db: Db) -> None:
    """Forget the key and stop tracing (owners and admins)."""
    await tracing_controller.remove_tracing(db, access)
