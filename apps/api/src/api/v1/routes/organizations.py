import uuid

from fastapi import APIRouter, status

from src.api.deps import AppSettings, Catalog, CurrentUser, Db, Limiter, OrgAccess, Runs
from src.controllers import organization_controller
from src.schemas.organization import (
    CheckerAnswer,
    CheckersOut,
    MemberOut,
    MemberRoleUpdate,
    OrgCreate,
    OrgOut,
    OrgUpdate,
)

router = APIRouter(prefix="/orgs", tags=["organizations"])


@router.get("")
async def list_my_orgs(user: CurrentUser, db: Db) -> list[OrgOut]:
    """The organizations you belong to, with your role in each."""
    return await organization_controller.list_mine(db, user)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_org(body: OrgCreate, user: CurrentUser, db: Db, limiter: Limiter) -> OrgOut:
    """A new organization. Whoever creates it is its owner, as with the first one at sign-up.
    At most 5 an hour per person (429 with Retry-After)."""
    return await organization_controller.create(db, user, body, limiter=limiter)


@router.get("/{org_id}")
async def get_org(access: OrgAccess) -> OrgOut:
    return organization_controller.get_one(access)


@router.patch("/{org_id}")
async def update_org(body: OrgUpdate, access: OrgAccess, db: Db, settings: AppSettings) -> OrgOut:
    """Rename the organization or change its address and settings. Owners and admins only."""
    return await organization_controller.update(db, access, body, settings)


@router.get("/{org_id}/checkers")
async def list_checkers(access: OrgAccess, runs: Runs) -> CheckersOut:
    """The other AI companies that could check bots' work with a connected key, and which may (ADR 0041).
    A checker reads the request, the answer and what was done, so each needs a yes."""
    return await organization_controller.checkers(access, runs)


@router.post("/{org_id}/checkers")
async def answer_checker(body: CheckerAnswer, access: OrgAccess, db: Db, runs: Runs) -> CheckersOut:
    """Say yes or no to one company. Owners and admins only. Any answer stops the question on receipts."""
    return await organization_controller.answer_checker(db, access, body, runs)


@router.get("/{org_id}/members")
async def list_members(access: OrgAccess, db: Db) -> list[MemberOut]:
    return await organization_controller.members(db, access)


@router.patch("/{org_id}/members/{user_id}")
async def change_member_role(user_id: uuid.UUID, body: MemberRoleUpdate, access: OrgAccess, db: Db) -> MemberOut:
    """Owners and admins change roles; only owners make or unmake owners."""
    return await organization_controller.change_role(db, access, user_id, body)


@router.delete("/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(user_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs, catalog: Catalog) -> None:
    """Remove someone (owners and admins), or leave (your own id). The last owner can't leave.
    Their own model keys here go with them. They leave the organization's groups; a group left
    with nobody in it is deleted."""
    await organization_controller.remove_member(db, access, runs, user_id, catalog=catalog)
