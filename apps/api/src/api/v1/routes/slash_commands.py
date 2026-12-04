from fastapi import APIRouter

from src.api.deps import OrgAccess
from src.controllers import slash_command_controller
from src.schemas.slash_command import SlashCommandOut

router = APIRouter(prefix="/orgs/{org_id}/slash-commands", tags=["slash commands"])


@router.get("")
async def list_slash_commands(_access: OrgAccess) -> list[SlashCommandOut]:
    """What typing `/` in a chat offers, in menu order. Under the organization so its own commands
    can join the list later. A message that starts with a `task` command's `/name` is read by the
    bot as that command; an `app` command is done by the app and a message with one is refused."""
    return slash_command_controller.list_slash_commands()
