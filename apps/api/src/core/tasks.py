"""Ending asyncio tasks without losing one."""

import asyncio
from collections.abc import Collection
from typing import Any


async def until_ended(tasks: Collection[asyncio.Task[Any]]) -> None:
    """Waits until all of them have ended. What they ended with is no concern here, and isn't logged: ask them.
    Cancelling them is up to the caller, once.

    When whoever waits here is cancelled meanwhile, that comes out only once they have ended. `gather` would pass it on
    to them, and a task that's cancelled a second time leaves behind what it was still closing (a connection to the
    database); `wait` would leave the tasks themselves behind."""
    cancelled: asyncio.CancelledError | None = None
    while going := [task for task in tasks if not task.done()]:
        try:
            await asyncio.wait(going)
        except asyncio.CancelledError as error:
            cancelled = error
    for task in tasks:
        if not task.cancelled():
            task.exception()  # asked for, or asyncio logs it as forgotten
    if cancelled is not None:
        raise cancelled
