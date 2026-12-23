from fastapi import APIRouter

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import undo_controller
from src.schemas.undo import UndoIn, UndoOut

router = APIRouter(prefix="/orgs/{org_id}/actions", tags=["approvals"])


@router.post("/undo")
async def undo(body: UndoIn, access: OrgAccess, db: Db, runs: Runs) -> UndoOut:
    """Undo what a bot did (ADR 0051): the `undo.actionIds` of a receipt's row or an away action, 1 to 100 of
    one chat (400). Answers for each: `undone`, `kept` (it changed since, so it stays) or `failed` (try again).
    Once: a second click finds it `undone`, with who did it. The receipt and one line in the chat come as
    `message_saved` events. 404 unless you're in the chat; 403 when only someone else may decide this."""
    return await undo_controller.undo(db, access, runs, body)
