"""Handles requests about Slack (ADR 0063): the organization's app (owners and admins), and each member's own
connection."""

from urllib.parse import urlencode

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.channels.slack.client import SlackKeys
from src.channels.slack.manifest import link
from src.core.errors import BadRequest
from src.models import ChannelApp
from src.runtime.runner import RunManager
from src.schemas.channel import (
    MySlackAccountOut,
    MySlackIn,
    MySlackOut,
    SlackAppIn,
    SlackAppOut,
    SlackCodeOut,
    SlackKeysIn,
    SlackOut,
)
from src.services import channel_service


async def get_slack(db: AsyncSession, access: Access, runs: RunManager) -> SlackOut:
    app = await channel_service.app_of(db, access.org.id)
    return SlackOut(
        make_app_url=link(),
        app=await _app_out(db, runs, app) if app else None,
        unavailable=channel_service.unavailable(runs.settings),
    )


async def save_keys(db: AsyncSession, access: Access, runs: RunManager, body: SlackKeysIn) -> SlackOut:
    """Asks Slack before anything is saved. The listener opens the line once it is."""
    access.require_admin()
    if why_not := channel_service.unavailable(runs.settings):
        raise BadRequest(why_not)
    keys = SlackKeys(bot=body.bot_key.get_secret_value(), app=body.app_key.get_secret_value())
    org_id, user_id = access.org.id, access.user.id
    await db.rollback()  # nothing open while Slack is asked
    who = await channel_service.check(runs.channels, keys)
    app = await channel_service.save_app(db, runs.channels, org_id=org_id, user_id=user_id, keys=keys, who=who)
    await runs.queue.defer(channel_service.refresh_job(), db=db)
    await db.commit()
    return SlackOut(make_app_url=link(), app=await _app_out(db, runs, app))


async def change_app(db: AsyncSession, access: Access, runs: RunManager, body: SlackAppIn) -> SlackOut:
    access.require_admin()
    app = await channel_service.require_app(db, access.org.id)
    await channel_service.set_approvals(db, app, user_id=access.user.id, allowed=body.approvals)
    await db.commit()
    return await get_slack(db, access, runs)


async def remove_app(db: AsyncSession, access: Access, runs: RunManager) -> None:
    access.require_admin()
    app = await channel_service.require_app(db, access.org.id)
    await channel_service.remove_app(db, app, user_id=access.user.id)
    await runs.queue.defer(channel_service.refresh_job(), db=db)
    await db.commit()
    await channel_service.make_worthless(runs.channels, app)


async def my_slack(db: AsyncSession, access: Access, runs: RunManager) -> MySlackOut:
    app = await channel_service.app_of(db, access.org.id)
    unavailable = channel_service.unavailable(runs.settings)
    if app is None:
        return MySlackOut(
            workspace=None,
            working=False,
            approvals=False,
            open_url=None,
            account=None,
            code_until=None,
            unavailable=unavailable,
        )
    account = await channel_service.account_here(db, app.id, access.user.id)
    code = await channel_service.open_code(db, app.id, access.user.id)
    shown = None
    if account:
        first = await channel_service.answers_first(db, access.org.id, account)
        shown = MySlackAccountOut(
            name=account.shown_name,
            linked_at=account.linked_at,
            first_bot_id=account.first_bot_id,
            answers_first=first.id if first else None,
            may_approve=account.may_approve,
        )
    return MySlackOut(
        workspace=app.name,
        working=app.state == "on" and unavailable is None,
        approvals=app.approvals,
        open_url=_open_url(app),
        account=shown,
        code_until=code.expires_at if code else None,
        unavailable=unavailable,
    )


async def new_code(db: AsyncSession, access: Access, runs: RunManager) -> SlackCodeOut:
    if why_not := channel_service.unavailable(runs.settings):
        raise BadRequest(why_not)
    app = await channel_service.require_app(db, access.org.id)
    code, until = await channel_service.new_code(db, app, access.user.id)
    await db.commit()
    return SlackCodeOut(message=f"connect {code}", expires_at=until)


async def change_mine(db: AsyncSession, access: Access, runs: RunManager, body: MySlackIn) -> MySlackOut:
    account = await channel_service.require_account(db, access.org.id, access.user.id)
    if "first_bot_id" in body.model_fields_set:
        await channel_service.choose_first(db, access.org.id, account, body.first_bot_id)
    if body.may_approve is not None:
        account.may_approve = body.may_approve
    await db.commit()
    return await my_slack(db, access, runs)


async def disconnect(db: AsyncSession, access: Access) -> None:
    app = await channel_service.require_app(db, access.org.id)
    account = await channel_service.require_account(db, access.org.id, access.user.id)
    await channel_service.unlink(db, app, account)
    await db.commit()


async def _app_out(db: AsyncSession, runs: RunManager, app: ChannelApp) -> SlackAppOut:
    unavailable = channel_service.unavailable(runs.settings)  # set up before this server slept
    return SlackAppOut(
        workspace=app.name,
        url=app.about.get("url", ""),
        state="on" if app.state == "on" and unavailable is None else "broken",
        problem=unavailable or app.last_error,
        shared=app.shared_since is not None,
        last_heard_at=app.last_heard_at,
        people=await channel_service.people(db, app.id),
        approvals=app.approvals,
    )


def _open_url(app: ChannelApp) -> str:
    """The app's own conversation when we know its id, else the workspace."""
    if app_id := app.about.get("app_id"):
        return f"https://slack.com/app_redirect?{urlencode({'app': app_id, 'team': app.about['team_id']})}"
    return str(app.about.get("url") or "https://slack.com")
