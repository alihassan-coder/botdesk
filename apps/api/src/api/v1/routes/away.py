from fastapi import APIRouter, status

from src.api.deps import AppSettings, Db, OrgAccess, Runs
from src.controllers import away_controller
from src.schemas.away import AwayReportOut, DailyEmailIn, DailyEmailOut, SeenIn

router = APIRouter(prefix="/orgs/{org_id}/away", tags=["away"])
unsubscribe_router = APIRouter(prefix="/away", tags=["away"])


@router.get("")
async def report(access: OrgAccess, db: Db, runs: Runs, settings: AppSettings) -> AwayReportOut:
    """What your bots did since you were last here, from their records; what waits for you; what runs next."""
    return await away_controller.report(db, access, runs, settings)


@router.post("/seen", status_code=status.HTTP_204_NO_CONTENT)
async def seen(body: SeenIn, access: OrgAccess, db: Db) -> None:
    """You saw the report made at `until`: the next one starts there. With `done`, this one is put away now;
    without it, it stays for an hour, so a reload shows it again."""
    await away_controller.seen(db, access, body)


@router.get("/email")
async def daily_email(access: OrgAccess, db: Db, settings: AppSettings) -> DailyEmailOut:
    """Your daily email: when it goes out, and whether this server can send any."""
    return await away_controller.daily_email(db, access, settings)


@router.put("/email")
async def set_daily_email(body: DailyEmailIn, access: OrgAccess, db: Db, settings: AppSettings) -> DailyEmailOut:
    """Switch your daily email on (`minute` of the day, UTC) or off (null). 409 when the server sends no email."""
    return await away_controller.set_daily_email(db, access, body.minute, settings)


@unsubscribe_router.post("/unsubscribe/{token}", status_code=status.HTTP_204_NO_CONTENT)
async def unsubscribe(token: str, db: Db, settings: AppSettings) -> None:
    """Public: switches off the daily email the link came in. Used by the web app's page and by mail apps'
    own unsubscribe button. Works any number of times."""
    await away_controller.unsubscribe(db, token, settings)
