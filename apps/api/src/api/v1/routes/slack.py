from fastapi import APIRouter, status

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import channel_controller
from src.schemas.channel import MySlackIn, MySlackOut, SlackAppIn, SlackCodeOut, SlackKeysIn, SlackOut

router = APIRouter(prefix="/orgs/{org_id}/slack", tags=["slack"])


@router.get("")
async def get_slack(access: OrgAccess, db: Db, runs: Runs) -> SlackOut:
    """The organization's Slack app and how it's doing (ADR 0063). Every member may see it; never a key."""
    return await channel_controller.get_slack(db, access, runs)


@router.put("")
async def save_slack_keys(body: SlackKeysIn, access: OrgAccess, db: Db, runs: Runs) -> SlackOut:
    """Owners and admins: the two keys of the organization's own Slack app, checked with Slack before they're saved.
    400 says what's wrong with them."""
    return await channel_controller.save_keys(db, access, runs, body)


@router.patch("")
async def change_slack(body: SlackAppIn, access: OrgAccess, db: Db, runs: Runs) -> SlackOut:
    """Owners and admins: whether members may approve small things from Slack."""
    return await channel_controller.change_app(db, access, runs, body)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def remove_slack(access: OrgAccess, db: Db, runs: Runs) -> None:
    """Owners and admins: remove it with everybody's connection, and make its bot key worthless in Slack. The chats
    stay in BotDesk."""
    await channel_controller.remove_app(db, access, runs)


@router.get("/me")
async def my_slack(access: OrgAccess, db: Db, runs: Runs) -> MySlackOut:
    """Your own connection. Ask again every few seconds while a code is open: it changes once you said yes there."""
    return await channel_controller.my_slack(db, access, runs)


@router.post("/me/code", status_code=status.HTTP_201_CREATED)
async def new_slack_code(access: OrgAccess, db: Db, runs: Runs) -> SlackCodeOut:
    """The line to send to the app in Slack. Works once, for ten minutes; the one before stops working."""
    return await channel_controller.new_code(db, access, runs)


@router.patch("/me")
async def change_my_slack(body: MySlackIn, access: OrgAccess, db: Db, runs: Runs) -> MySlackOut:
    """Who answers you first there, and whether you may approve small things there."""
    return await channel_controller.change_mine(db, access, runs, body)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_my_slack(access: OrgAccess, db: Db) -> None:
    """Your connection and every open button there. What's in Slack stays there, and your chats stay in BotDesk."""
    await channel_controller.disconnect(db, access)
