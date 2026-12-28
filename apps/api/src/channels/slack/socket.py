"""One line to Slack (Socket Mode), held by the six rules of the design:

1. Save first, then confirm: Slack repeats what isn't confirmed.
2. A line counts only after Slack's `hello`.
3. When Slack announces a restart, or after 30 silent minutes, the new line opens before the old one closes.
4. After every opening, `opened` reads back what was missed (`channels/listener.py`).
5. `hello` says how many lines this app has: `opened` hears that too.
6. Nothing here touches the database.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from src.channels.base import ChannelError, Gone, Refused, Wait
from src.core.errors import kind_of
from src.core.tasks import until_ended

logger = logging.getLogger(__name__)
# What the library itself writes contains the line's address, which is a secret.
_silent = logging.getLogger("botdesk.slack.line")
_silent.setLevel(logging.CRITICAL + 1)
_silent.propagate = False

HELLO_SECONDS = 30.0
SILENT_SECONDS = 30 * 60.0
SAVING_SECONDS = 10.0  # for a delivery that's being saved when its line is replaced
TRY_AGAIN = (1.0, 2.0, 5.0, 15.0, 30.0, 60.0)
LARGEST = 4 * 1024 * 1024  # one delivery; Slack's are far smaller
TURNED_OFF = "link_disabled"


class LineBroke(Exception):
    """This line is over. Never says its address."""


class Line(Protocol):
    async def recv(self) -> str | bytes:
        """The next delivery. `LineBroke` when there won't be one. Safe to cancel."""
        ...

    async def send(self, message: str) -> None: ...

    async def close(self) -> None: ...


Connect = Callable[[str], Awaitable[Line]]


@dataclass(frozen=True)
class Hello:
    app_id: str
    lines: int  # how many this app has open right now, wherever
    # Nothing was open before it, so something may have been missed. False: the line before was still there.
    after_a_gap: bool = True


@dataclass(frozen=True)
class Delivery:
    kind: str
    payload: dict[str, Any] = field(repr=False)


class WebSocketLine:
    """A real line, with the library the web server already uses. It answers Slack's pings and notices by its own
    pings when nobody is there any more."""

    def __init__(self, socket: Any) -> None:
        self._socket = socket

    async def recv(self) -> str | bytes:
        from websockets.exceptions import ConnectionClosed

        try:
            received: str | bytes = await self._socket.recv()
        except ConnectionClosed:
            raise LineBroke("The line to Slack closed.") from None
        return received

    async def send(self, message: str) -> None:
        from websockets.exceptions import ConnectionClosed

        try:
            await self._socket.send(message)
        except ConnectionClosed:
            raise LineBroke("The line to Slack closed.") from None

    async def close(self) -> None:
        await self._socket.close()


async def connect(address: str) -> Line:
    from websockets.asyncio.client import connect as open_socket
    from websockets.exceptions import WebSocketException

    try:
        return WebSocketLine(await open_socket(address, open_timeout=15, max_size=LARGEST, logger=_silent))
    except (OSError, TimeoutError, WebSocketException) as error:
        raise LineBroke(f"No line to Slack ({type(error).__name__}).") from None


class SlackLine:
    """Keeps one app's line open until it's cancelled. `run` ends by itself only when a person has to do something:
    it raises `Gone` (the key is worthless) or `Refused` (Slack won't open a line for this app)."""

    def __init__(
        self,
        *,
        ticket: Callable[[], Awaitable[str]],  # the address of a new line
        handle: Callable[[Delivery], Awaitable[None]],  # returns once it's saved
        opened: Callable[[Hello], None],  # must not wait
        connect: Connect = connect,
        hello_seconds: float = HELLO_SECONDS,
        silent_seconds: float = SILENT_SECONDS,
        try_again: tuple[float, ...] = TRY_AGAIN,
    ) -> None:
        self._ticket = ticket
        self._handle = handle
        self._opened = opened
        self._connect = connect
        self._hello_seconds = hello_seconds
        self._silent_seconds = silent_seconds
        self._try_again = try_again
        self._renew = asyncio.Event()
        self._reading: asyncio.Task[None] | None = None

    @property
    def is_open(self) -> bool:
        return self._reading is not None and not self._reading.done()

    def renew(self) -> None:
        """Open a new line, then close this one."""
        self._renew.set()

    async def run(self) -> None:
        now: tuple[Line, asyncio.Task[None]] | None = None
        try:
            while True:
                line, hello = await self._open()
                hello = replace(hello, after_a_gap=now is None or now[1].done())
                self._renew.clear()
                self._opened(hello)  # before the first delivery is read: it says whether something was missed
                before, now = now, (line, asyncio.create_task(self._read(line), name="slack line"))
                self._reading = now[1]
                if before:
                    await self._replaced(*before)
                await self._until_it_needs_a_new_one(now[1])
        finally:
            if now:
                now[1].cancel()
                try:
                    await _end(now[0])
                finally:
                    await until_ended([now[1]])

    async def _open(self) -> tuple[Line, Hello]:
        """Tries until it works. The line before goes on delivering meanwhile."""
        tries = 0
        while True:
            line: Line | None = None
            try:
                line = await self._connect(await self._ticket())
                async with asyncio.timeout(self._hello_seconds):
                    return line, await self._hello(line)
            except (Gone, Refused):
                raise
            except (LineBroke, TimeoutError, ChannelError) as error:
                wait = self._try_again[min(tries, len(self._try_again) - 1)]
                if isinstance(error, Wait):
                    wait = max(wait, error.seconds)
                logger.info("No line to Slack yet (%s); trying again in %.0f s", type(error).__name__, wait)
            except asyncio.CancelledError:
                if line:
                    await _end(line)
                raise
            if line:
                await _end(line)
            tries += 1
            await asyncio.sleep(wait)

    async def _hello(self, line: Line) -> Hello:
        while True:
            said = _parsed(await line.recv())
            if said.get("type") == "hello":
                about = said.get("connection_info") or {}
                lines = said.get("num_connections")
                return Hello(str(about.get("app_id", "")), lines if isinstance(lines, int) else 1)
            if said.get("type") == "disconnect":
                raise _ended(said)

    async def _until_it_needs_a_new_one(self, reading: asyncio.Task[None]) -> None:
        asked = asyncio.create_task(self._renew.wait())
        try:
            await asyncio.wait({reading, asked}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            asked.cancel()
        if reading.done() and not reading.cancelled() and (error := reading.exception()):
            if isinstance(error, (Gone, Refused)):
                raise error
            logger.info("The line to Slack ended (%s)", type(error).__name__)

    async def _read(self, line: Line) -> None:
        """Until the line breaks. When only a new one is wanted, it says so and reads on: until that one is there,
        everything still comes through here."""
        while True:
            try:
                async with asyncio.timeout(self._silent_seconds):
                    said = _parsed(await line.recv())
            except TimeoutError:
                self.renew()
                continue
            match said.get("type"):
                case "disconnect":
                    if said.get("reason") == TURNED_OFF:
                        raise _ended(said)
                    self.renew()
                case "events_api" | "interactive" | "slash_commands":
                    await self._pass_on(line, said)
                case _:
                    pass

    async def _pass_on(self, line: Line, said: dict[str, Any]) -> None:
        envelope, payload = said.get("envelope_id"), said.get("payload")
        if not isinstance(envelope, str) or not isinstance(payload, dict):
            return
        try:
            await self._handle(Delivery(str(said["type"]), payload))
        except Exception as error:  # not saved, so not confirmed: Slack sends it again
            logger.warning("A delivery from Slack wasn't saved (%s)", kind_of(error))
            return
        await line.send(json.dumps({"envelope_id": envelope}))

    @staticmethod
    async def _replaced(line: Line, reading: asyncio.Task[None]) -> None:
        """What is being saved is finished first: only its confirmation is lost, and a repeat does nothing. When we're
        cancelled ourselves it isn't waited for, and that goes on to whoever called: this only ends the line before."""
        try:
            await _end(line)
            await asyncio.wait([reading], timeout=SAVING_SECONDS)
        finally:
            reading.cancel()
            await until_ended([reading])


async def _end(line: Line) -> None:
    """Closes it, also when whoever does so is cancelled meanwhile: nothing may come down it any more."""

    async def close() -> None:
        with contextlib.suppress(Exception):
            async with asyncio.timeout(5):
                await line.close()

    await until_ended([asyncio.create_task(close(), name="slack line closes")])


def _ended(said: dict[str, Any]) -> Exception:
    if said.get("reason") == TURNED_OFF:
        return Refused(TURNED_OFF)
    return LineBroke("Slack closed the line.")


def _parsed(received: str | bytes) -> dict[str, Any]:
    try:
        said = json.loads(received)
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}
