"""A database that doesn't answer (ADR 0061): every request says so within seconds instead of hanging, the next ones
at once, and nothing but a connection that can't be made counts as "it doesn't answer"."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from psycopg import OperationalError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from src.core import breaker as breaker_module
from src.core import database
from src.core.breaker import Breaker, NotAnswering, keep_trying
from src.core.config import Settings
from src.core.database import create_engine, postgres_connect_args
from src.main import create_app
from tests.conftest import _client_for, postgres_url

PATIENCE = 0.3  # instead of 5 seconds


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Database:
    """What `AsyncConnection.connect` meets: `answer` is called each time someone knocks."""

    def __init__(self, answer: Callable[[], Any]) -> None:
        self.answer = answer
        self.knocks = 0

    async def connect(self, *_args: Any, **_options: Any) -> Any:
        self.knocks += 1
        found = self.answer()
        return await found if asyncio.iscoroutine(found) else found


def _refuse() -> None:
    raise OperationalError("connection refused")


A_CONNECTION: Any = "a connection"


def _there() -> Any:
    return A_CONNECTION


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> Database:
    found = Database(_refuse)
    monkeypatch.setattr(breaker_module, "AsyncConnection", found)
    return found


async def _fail(breaker: Breaker, times: int = 2) -> None:
    for _ in range(times):
        with pytest.raises(NotAnswering):
            await breaker.connect()


async def test_after_two_failures_the_next_ones_are_refused_and_one_asks_again(db: Database) -> None:
    clock = Clock()
    breaker = Breaker(clock)

    async def slowly() -> None:
        clock.now += 5
        _refuse()

    db.answer = lambda: slowly()
    await _fail(breaker, times=20)
    assert db.knocks == 2  # nobody else waited for it

    clock.now += 10  # one asks again, and the others still don't wait with it
    asking = asyncio.Event()
    told = asyncio.Event()

    async def undecided() -> Any:
        asking.set()
        await told.wait()
        return A_CONNECTION

    db.answer = lambda: undecided()
    asker = asyncio.create_task(breaker.connect())
    await asking.wait()
    await _fail(breaker, times=1)
    assert db.knocks == 3

    told.set()  # it answers: over at once, for everyone
    assert await asker == A_CONNECTION
    db.answer = _there
    assert await breaker.connect() == A_CONNECTION


async def test_one_failure_is_no_outage_however_often_it_happens(db: Database) -> None:
    breaker = Breaker(Clock())
    for _ in range(5):
        db.answer = _refuse
        await _fail(breaker, times=1)
        assert not breaker.refusing
        db.answer = _there  # the next one gets through, so it was that connection and not the database
        assert await breaker.connect() == A_CONNECTION


async def test_a_database_that_refuses_at_once_is_asked_again_a_second_later(db: Database) -> None:
    clock = Clock()
    breaker = Breaker(clock)
    await _fail(breaker)
    assert breaker.refusing

    clock.now += 1  # a restart of a database next door is over in seconds, and nobody waited long to learn it
    db.answer = _there
    assert await breaker.connect() == A_CONNECTION


async def test_connections_that_fail_while_others_get_through_are_no_outage(db: Database) -> None:
    clock = Clock()
    breaker = Breaker(clock)
    late = asyncio.Event()

    async def unlucky() -> None:
        await late.wait()
        _refuse()

    db.answer = lambda: unlucky()
    slow = [asyncio.create_task(breaker.connect()) for _ in range(3)]
    await asyncio.sleep(0)
    clock.now += 1
    db.answer = _there
    await breaker.connect()

    clock.now += 4
    late.set()
    for connecting in slow:
        with pytest.raises(NotAnswering):
            await connecting
    assert not breaker.refusing


async def test_connections_opened_together_are_one_failure(db: Database) -> None:
    """One short hiccup hits all that are being opened in that moment."""
    clock = Clock()
    breaker = Breaker(clock)
    over = asyncio.Event()

    async def unlucky() -> None:
        await over.wait()
        _refuse()

    db.answer = lambda: unlucky()
    together = [asyncio.create_task(breaker.connect()) for _ in range(5)]
    await asyncio.sleep(0)
    clock.now += 1
    over.set()
    for connecting in together:
        with pytest.raises(NotAnswering):
            await connecting
        clock.now += 0.01
    assert not breaker.refusing

    await _fail(breaker, times=1)  # begun after that, and it fails too
    assert breaker.refusing


async def test_a_job_is_never_refused(db: Database) -> None:
    clock = Clock()
    breaker = Breaker(clock)
    await _fail(breaker)
    assert breaker.refusing

    db.answer = _there
    with keep_trying():
        assert await breaker.connect() == A_CONNECTION
    assert not breaker.refusing


def test_every_pool_gives_up_on_a_connection_after_five_seconds() -> None:
    assert postgres_connect_args("postgresql://u:p@localhost/db") == {"connect_timeout": 5}
    assert postgres_connect_args("postgresql://u:p@ep-x-pooler.example/db")["connect_timeout"] == 5


# The whole app, in front of a database that takes the connection and then never says a word


@asynccontextmanager
async def _silent_server() -> AsyncIterator[tuple[int, list[int]]]:
    """Its port, and a list that grows with each connection made to it."""
    knocks: list[int] = []

    async def say_nothing(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        knocks.append(1)
        try:
            await asyncio.sleep(60)
        finally:
            writer.close()

    server = await asyncio.start_server(say_nothing, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1], knocks
    finally:
        server.close()
        server.close_clients()


@asynccontextmanager
async def _app_without_a_database() -> AsyncIterator[tuple[httpx.AsyncClient, list[int]]]:
    async with _silent_server() as (port, knocks):
        url = f"postgresql://botdesk:not-real@127.0.0.1:{port}/botdesk"
        app = create_app(
            Settings(environment="test", database_url=url, worker_mode="separate", stand_in_model=True, _env_file=None)
        )
        async with app.router.lifespan_context(app), await _client_for(app) as http:
            yield http, knocks


@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(breaker_module, "CONNECT_SECONDS", PATIENCE)
    monkeypatch.setattr(database, "CONNECT_SECONDS", PATIENCE)
    monkeypatch.setattr(breaker_module, "SHORTEST_PAUSE", 10.0)  # a slow test machine isn't a second chance


async def test_the_api_starts_and_says_that_the_database_is_silent(impatient: None) -> None:
    async with _app_without_a_database() as (client, _):
        assert (await client.get("/api/v1/health")).status_code == 200  # the API itself is there
        client.cookies.set("botdesk_session", "someone")
        chats = "/api/v1/orgs/7d1e5c9a-3b60-4f8c-9a6e-93b7c91f4e2a/threads"
        for path in ("/api/v1/health/database", "/api/v1/auth/me", chats):
            response = await client.get(path)
            assert response.status_code == 503, path
            assert response.json()["code"] == "database_unavailable"
            assert "database isn't answering" in response.json()["detail"]


SOMETHING = "7d1e5c9a-3b60-4f8c-9a6e-93b7c91f4e2a"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", f"/api/v1/orgs/{SOMETHING}/routines"),
        ("PATCH", f"/api/v1/orgs/{SOMETHING}/routines/{SOMETHING}"),
        ("DELETE", f"/api/v1/orgs/{SOMETHING}/routines/{SOMETHING}"),
        ("PUT", f"/api/v1/orgs/{SOMETHING}/bots/{SOMETHING}/tools"),
    ],
)
async def test_a_change_isnt_told_to_try_again_just_like_that(impatient: None, method: str, path: str) -> None:
    """The database can go after the work was saved, so nobody here knows whether it was."""
    async with _app_without_a_database() as (client, _):
        client.cookies.set("botdesk_session", "someone")
        response = await client.request(method, path)
        assert (response.status_code, response.json()) == (
            503,
            {
                "detail": "BotDesk's database stopped answering. Check whether this was saved before you try again.",
                "code": "database_unavailable",
            },
        )


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/auth/me", None),
        ("POST", "/api/v1/auth/sign-in", {"email": "ali@acme.dev", "password": "not-a-real-one-123"}),
        ("POST", "/api/v1/auth/sign-out", None),
        ("POST", "/api/v1/auth/forgot-password", {"email": "ali@acme.dev"}),
        ("POST", f"/api/v1/orgs/{SOMETHING}/threads/{SOMETHING}/read", None),
        ("POST", f"/api/v1/orgs/{SOMETHING}/providers/openai/test", None),
        ("POST", f"/api/v1/orgs/{SOMETHING}/skills/preview", None),
    ],
)
async def test_what_keeps_nothing_is_simply_tried_again(
    impatient: None, method: str, path: str, body: dict[str, str] | None
) -> None:
    async with _app_without_a_database() as (client, _):
        client.cookies.set("botdesk_session", "someone")
        response = await client.request(method, path, json=body)
        assert (response.status_code, response.json()) == (
            503,
            {
                "detail": "BotDesk's database isn't answering. Try again in a moment.",
                "code": "database_unavailable",
            },
        )


async def test_only_the_first_requests_wait_for_a_silent_database(impatient: None) -> None:
    async with _app_without_a_database() as (client, _):
        client.cookies.set("botdesk_session", "someone")
        started = time.monotonic()
        # More at once than there are connections: those in line are told as soon as the others are.
        answers = await asyncio.gather(*(client.get("/api/v1/auth/me") for _ in range(30)))
        assert {a.status_code for a in answers} == {503}
        assert time.monotonic() - started < 10 * PATIENCE  # and not the 30 seconds a pool lets you wait

        started = time.monotonic()
        assert (await client.get("/api/v1/auth/me")).status_code == 503
        assert time.monotonic() - started < PATIENCE


async def test_who_isnt_signed_in_is_told_that_without_the_database(impatient: None) -> None:
    async with _app_without_a_database() as (client, knocks):
        before = len(knocks)
        assert (await client.get("/api/v1/auth/me")).status_code == 401
        assert len(knocks) == before


async def test_the_worker_check_doesnt_hang_either(impatient: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.jobs.postgres.CONNECT_SECONDS", PATIENCE)
    async with _app_without_a_database() as (client, _):
        response = await client.get("/api/v1/health/worker")
        assert response.status_code == 503
        assert "code" not in response.json()  # nobody knows whether a worker runs: never "bots are paused"


# A real database


@pytest.mark.postgres
async def test_nothing_but_a_failed_connection_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A wrong statement, one that takes too long and a pool that is full are trouble, but not an outage."""
    monkeypatch.setattr(database, "CONNECT_SECONDS", PATIENCE)
    monkeypatch.setattr(database, "POOL_WAIT_SECONDS", 2 * PATIENCE)
    breaker = Breaker()
    url = Settings(database_url=postgres_url(), _env_file=None).sqlalchemy_url
    engine = create_engine(url, breaker=breaker)
    try:
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError):
                await connection.execute(text("SELECT nothing_there"))
            await connection.rollback()
            await connection.execute(text("SET LOCAL statement_timeout = 50"))
            with pytest.raises(DBAPIError):
                await connection.execute(text("SELECT pg_sleep(1)"))
        assert not breaker.refusing

        held = [await engine.connect() for _ in range(10)]  # every connection there is
        with pytest.raises(PoolTimeoutError):
            await engine.connect()
        assert not breaker.refusing
        for connection in held:
            await connection.close()
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()


def _outage(breaker: Breaker, clock: Clock) -> None:
    clock.now += 1
    for _ in range(2):
        breaker._failed(clock.now, OperationalError("nobody home"))
    assert breaker.refusing


@pytest.mark.postgres
async def test_a_connection_that_is_there_is_used_whatever_the_breaker_thinks() -> None:
    clock = Clock()
    breaker = Breaker(clock)
    url = Settings(database_url=postgres_url(), _env_file=None).sqlalchemy_url
    engine = create_engine(url, breaker=breaker, idle_ping_seconds=0)
    try:
        async with engine.connect():
            pass
        _outage(breaker, clock)
        async with engine.connect() as connection:  # from the pool, tested first, and that worked
            assert not breaker.refusing
            _outage(breaker, clock)
            assert await connection.scalar(text("SELECT 1")) == 1  # one that was open all along
            assert not breaker.refusing
    finally:
        await engine.dispose()
