"""Notifications on people's phones and browsers (ADR 0048). About a person, not an organization: a phone
hears from the bots of every organization its owner is in."""

import uuid

from fastapi import APIRouter, Request, status

from src.api.deps import CurrentUser, Db, Limiter, Runs, session_token
from src.api.keeps_nothing import keeps_nothing
from src.controllers import push_controller
from src.schemas.push import LookingIn, PushDeviceIn, PushKindsIn, PushOut

router = APIRouter(prefix="/push", tags=["push"])


@router.get("")
async def read(request: Request, user: CurrentUser, db: Db, runs: Runs) -> PushOut:
    """The key to subscribe with, what you want to hear, and your devices with notifications on."""
    return await push_controller.read(db, runs, user, session_token(request))


@router.put("/device")
async def switch_on(
    body: PushDeviceIn, request: Request, user: CurrentUser, db: Db, runs: Runs, limiter: Limiter
) -> PushOut:
    """Notifications on for the device you're signed in on, until you sign out there. 400 when what the
    browser gave can't be a push service's. At most 10 devices: the oldest makes room."""
    return await push_controller.switch_on(db, runs, user, session_token(request), body, limiter=limiter)


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def switch_off(device_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    """Off for one of your devices, this one or another."""
    await push_controller.switch_off(db, user, device_id)


@router.patch("/kinds")
async def change_kinds(body: PushKindsIn, request: Request, user: CurrentUser, db: Db, runs: Runs) -> PushOut:
    """What to hear about, on all your devices: `approvals`, `finished`, `stuck`."""
    return await push_controller.change_kinds(db, runs, user, session_token(request), body)


@router.post("/test", status_code=status.HTTP_204_NO_CONTENT)
@keeps_nothing
async def try_it(request: Request, user: CurrentUser, db: Db, runs: Runs, limiter: Limiter) -> None:
    """Send a hello to the device you're on. 404 when notifications aren't on here; 409 when its push
    service didn't take it; 429 after a few."""
    await push_controller.try_it(db, runs, user, session_token(request), limiter=limiter)


@router.post("/looking", status_code=status.HTTP_204_NO_CONTENT)
@keeps_nothing
async def look(body: LookingIn, request: Request, user: CurrentUser, db: Db) -> None:
    """Someone is using BotDesk on this device now (`looking: true`, sent every half minute while they do),
    or they looked away. Phones stay quiet meanwhile."""
    await push_controller.look(db, session_token(request), body)
