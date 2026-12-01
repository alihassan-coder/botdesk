import uuid

from fastapi import APIRouter, status

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import approval_rule_controller
from src.schemas.approval import ApprovalRuleOut

router = APIRouter(prefix="/orgs/{org_id}/bots/{bot_id}/approval-rules", tags=["approvals"])


@router.get("")
async def list_rules(bot_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> list[ApprovalRuleOut]:
    """What this bot may do without asking ("Always allow", ADR 0026), oldest first. Saved while
    approving: `POST /approvals/{id}/decide` with `remember`."""
    return await approval_rule_controller.list_rules(db, access, runs, bot_id)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_rule(bot_id: uuid.UUID, rule_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """Remove a rule: the bot asks again from its next step. Owners, admins and whoever saved it."""
    await approval_rule_controller.remove_rule(db, access, bot_id, rule_id)
