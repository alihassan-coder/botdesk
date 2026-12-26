"""A database that doesn't answer is said so at once (ADR 0061), instead of every request waiting for it.

`Breaker.connect` makes each new connection of the app's engine (`core.database.create_engine`). It gives up
after `CONNECT_SECONDS`. After two failures in a row (the second begun after the first was over: one hiccup hits
all that are being opened) it refuses the next ones at once, and lets one of them ask the database again a little
later. **Only a connection that can't be made counts:** a slow query, a full pool or an error in a statement never
do. Connections that are already open are used as always, and any success ends it: a new connection, or a statement
on an open one.

Jobs are never refused (`keep_trying`): nobody watches them, and what a run wrote is lost when it can't be saved.
"""

import asyncio
import logging
import math
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from psycopg import AsyncConnection, OperationalError

logger = logging.getLogger(__name__)

CONNECT_SECONDS = 5  # to open one connection, in every pool we have
FAILURES_IN_A_ROW = 2  # one can be bad luck, while others get through
# After that, the next one is tried after twice the time that one took, within these: a database
# that refuses at once (it restarts) is back within a second, one that lets everybody wait is asked every 10.
SHORTEST_PAUSE = 1.0
LONGEST_PAUSE = 10.0

_keeps_trying: ContextVar[bool] = ContextVar("botdesk_keeps_trying", default=False)


@contextmanager
def keep_trying() -> Iterator[None]:
    """Inside, the breaker refuses nothing (and tasks started inside keep that)."""
    token = _keeps_trying.set(True)
    try:
        yield
    finally:
        _keeps_trying.reset(token)


class NotAnswering(OperationalError):
    """No connection to the database can be made. One of psycopg's own errors, so SQLAlchemy and whoever
    handles those treat it like any lost connection; `main.py` answers it with 503 `database_unavailable`."""


class Breaker:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._failures = 0  # since the last success
        self._ask_again_at: float | None = None  # None: nobody is refused
        self._answered_at = -math.inf
        self._failed_at = -math.inf

    @property
    def refusing(self) -> bool:
        """Whoever asks for a new connection now gets none (jobs always may try)."""
        too_soon = self._ask_again_at is not None and self._clock() < self._ask_again_at
        return too_soon and not _keeps_trying.get()

    async def connect(self, *args: Any, **options: Any) -> AsyncConnection[Any]:
        """psycopg's `AsyncConnection.connect`, unless the database just showed that it doesn't answer."""
        if self.refusing:
            raise NotAnswering("the database didn't answer a moment ago")
        asked_at = self._clock()
        if self._ask_again_at is not None:
            self._ask_again_at = asked_at + LONGEST_PAUSE  # this one asks; the others needn't wait with it
        try:
            # psycopg counts its own `connect_timeout` for each address of a host; this is for all of them.
            async with asyncio.timeout(CONNECT_SECONDS):
                connection = await AsyncConnection.connect(*args, **options)
        except (OperationalError, OSError, TimeoutError) as error:
            self._failed(asked_at, error)
            raise NotAnswering(str(error) or "the database didn't answer in time") from error
        self.answered()
        return connection

    def answered(self) -> None:
        """The database is there: a connection was made, or an open one was used."""
        if self._ask_again_at is not None:
            logger.info("The database answers again.")
        self._failures = 0
        self._ask_again_at = None
        self._answered_at = self._clock()

    def _failed(self, asked_at: float, error: Exception) -> None:
        if self._answered_at > asked_at:
            return  # it answered someone else meanwhile, so it's there
        if self._failed_at > asked_at:
            return  # opened together with one that failed: the same failure
        self._failed_at = self._clock()
        self._failures += 1
        if self._failures < FAILURES_IN_A_ROW:
            return
        if self._ask_again_at is None:
            logger.warning("The database doesn't answer (%s): %s", type(error).__name__, error)
        now = self._clock()
        self._ask_again_at = now + min(LONGEST_PAUSE, max(SHORTEST_PAUSE, 2 * (now - asked_at)))
