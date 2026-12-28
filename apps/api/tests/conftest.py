"""Test fixtures.

- `client`: a fresh app on an in-memory SQLite database. No network, runs anywhere in seconds.
  Bots don't reply here (runs are created but not started): these tests are about the API.
  Calls to model providers go to `providers` (a `FakeProviders`), never to the internet.
- `pg`: a fresh app on real Postgres (TEST_DATABASE_URL), with bots replying through the job
  queue (procrastinate, with the worker inside the app). Everything that depends on Postgres
  (runs, jobs, checkpoints, the one-run-per-chat guard, JSONB) is tested here.
  Skipped, with a reason, when TEST_DATABASE_URL isn't set.

Tests run on several workers (pytest-xdist, `-n`), except the Postgres ones: they share one
database and empty it before each test, so they run one at a time. Every test that reaches Postgres
is marked `postgres` (by itself when it uses `pg` or lives in a `*_postgres.py` file), and the
commands pick them with `-m postgres` or leave them out with `-m "not postgres"`.
"""

import asyncio
import ctypes
import os
import sys
import tempfile
from collections import Counter
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import event, text

# `src.main` builds an app when imported, and without an explicit ENVIRONMENT that app refuses to
# start without SECRET_KEY (it fails closed). Tests are a test environment; CI sets nothing.
os.environ.setdefault("ENVIRONMENT", "test")

from src.core.config import Settings
from src.core.database import Base, create_engine
from src.main import create_app
from src.runtime.runner import RunManager
from src.services.email_service import EmailMessage

# Custom servers in these tests live on "localhost" (answered by FakeProviders, never the
# network), so the SSRF guard is opted out of here, as on a developer's machine. The guard
# itself is tested in test_model_providers.py and test_url_guard.py.
# Bots' Local files go to a temporary folder, never apps/api/data.
TEST_SETTINGS = Settings(
    environment="test",
    database_url="sqlite+aiosqlite://",
    # Most tests try approvals on the demo's pretend tools; a real bot gets none (test_bindings.py).
    demo_tools_by_default=True,
    # Nothing is connected in most tests: bots answer with the stand-in model.
    stand_in_model=True,
    allow_private_model_urls=True,
    files_dir=tempfile.mkdtemp(prefix="botdesk-files-"),
    # Bots' browsers: the installed Chrome (tests skip without one), test pages on 127.0.0.1.
    browser_profiles_dir=tempfile.mkdtemp(prefix="botdesk-browsers-"),
    local_browser_channel="chrome",
    allow_private_browser_urls=True,
    browser_on_own_computers=True,  # off on a real server for now (test_browser_of_a_computer.py)
    _env_file=None,
)

PASSWORD = "correct-horse-battery"

# TEST_DATABASE_URL comes from the environment (CI) or apps/api/.env (your machine).
_local = Settings()
TEST_DATABASE_URL = _local.test_database_url
if TEST_DATABASE_URL and TEST_DATABASE_URL in (_local.database_url, _local.database_url_direct):
    raise RuntimeError("TEST_DATABASE_URL must be a separate database: the Postgres tests wipe it.")


def pytest_asyncio_loop_factories(config: pytest.Config, item: pytest.Item) -> Mapping[str, Callable[[], Any]]:
    """psycopg's async driver can't use Windows' default event loop; the selector loop works everywhere."""
    return {"selector": asyncio.SelectorEventLoop}


@pytest.hookimpl(tryfirst=True)  # before `-m` picks tests by their marks
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark `postgres` every test that uses the `pg` fixture or lives in a `*_postgres.py` file.
    With TEST_PART="2/3", keep the second third of the other tests' files: CI spreads them over machines."""
    for item in items:
        if "pg" in getattr(item, "fixturenames", ()) or item.path.name.endswith("_postgres.py"):
            item.add_marker(pytest.mark.postgres)
    if part := os.environ.get("TEST_PART"):
        number, parts = (int(n) for n in part.split("/"))
        sizes = [0] * parts
        chosen: set[Path] = set()
        files = Counter(item.path for item in items if not item.get_closest_marker("postgres"))
        for path, tests in sorted(files.items(), key=lambda file: (-file[1], file[0])):
            smallest = sizes.index(min(sizes))
            sizes[smallest] += tests
            if smallest == number - 1:
                chosen.add(path)
        items[:] = [item for item in items if item.path in chosen]


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int:
    """How many workers `-n auto` starts: one CPU stays free for you (at most 3 workers), and with
    under 2 GB of memory available, 2, since each worker loads the whole app."""
    workers = max(1, min(3, (os.cpu_count() or 1) - 1))
    available = _available_memory()
    if available is not None and available < 2 * 1024**3:
        workers = min(workers, 2)
    return workers


def _available_memory() -> int | None:
    """Bytes of memory free for new programs now (Linux and Windows), or None if unknown."""
    if sys.platform == "win32":

        class MemoryStatus(ctypes.Structure):  # Windows' MEMORYSTATUSEX
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong)
                for name in ("total", "available", "page", "page_free", "virtual", "virtual_free", "extended")
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.available)
        return None
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


async def _client_for(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


class FakeEmailSender:
    """Records emails instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


@pytest.fixture(autouse=True)
def second_opinions(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """None on the in-memory database (`tests/checking` has them, with its own `second_opinions`). They're asked in
    the background after an approval, and on its one connection that now and then breaks the run that goes on
    meanwhile ("cannot commit transaction - SQL statements in progress")."""

    async def nothing_to_say(*_: Any, **__: Any) -> bool:
        return False

    if request.node.get_closest_marker("postgres") is None:
        monkeypatch.setattr("src.runtime.runner.second_opinion", nothing_to_say)


@pytest.fixture
def outbox() -> FakeEmailSender:
    """The emails the `client` app sent (background tasks finish before the response returns)."""
    return FakeEmailSender()


Answer = Callable[[httpx.Request], httpx.Response]


class FakeProviders:
    """Stands in for every model provider's HTTP API: `answer(host, …)` says how a host replies.
    Hosts with no answer refuse the connection, like a server that's down."""

    def __init__(self) -> None:
        self.answers: dict[str, Answer] = {}
        self.requests: list[httpx.Request] = []

    def answer(self, host: str, body: Any = None, *, status: int = 200, handler: Answer | None = None) -> None:
        self.answers[host] = handler or (lambda _request: httpx.Response(status, json=body))

    def calls_to(self, host: str) -> int:
        return sum(1 for request in self.requests if request.url.host == host)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if answer := self.answers.get(request.url.host):
            return answer(request)
        raise httpx.ConnectError("connection refused", request=request)


@pytest.fixture
def providers() -> FakeProviders:
    return FakeProviders()


@asynccontextmanager
async def api_client(
    settings: Settings, providers: FakeProviders, outbox: FakeEmailSender | None = None
) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    """A fresh app on `settings` with fake providers; runs are created but never start."""
    app = create_app(settings, outbound=httpx.MockTransport(providers.handle))
    async with app.router.lifespan_context(app):
        app.state.runs.enabled = False
        app.state.email = outbox or FakeEmailSender()
        async with await _client_for(app) as http:
            yield app, http


@pytest.fixture
async def client(outbox: FakeEmailSender, providers: FakeProviders) -> AsyncIterator[httpx.AsyncClient]:
    async with api_client(TEST_SETTINGS, providers, outbox) as (_, http):
        yield http


@dataclass
class Postgres:
    client: httpx.AsyncClient
    runs: RunManager


_tables_created = False


# The same pinned schema the migration applies.
QUEUE_SCHEMA = Path(__file__).parent.parent / "migrations" / "sql" / "procrastinate-3.11.0.sql"
QUEUE_TABLES = "procrastinate_events, procrastinate_periodic_defers, procrastinate_jobs, procrastinate_workers"


async def _empty_database(url: str) -> None:
    """Create the tables once per test session (from the models, and the job queue's from
    procrastinate's schema when they're missing), then empty them before each test."""
    global _tables_created
    engine = create_engine(Settings(database_url=url, _env_file=None).sqlalchemy_url)
    async with engine.begin() as connection:
        if not _tables_created:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
            if not await connection.scalar(text("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")):
                raw = await connection.get_raw_connection()
                await raw.driver_connection.execute(QUEUE_SCHEMA.read_text(encoding="utf-8"))  # type: ignore[union-attr]
            _tables_created = True
        tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
        await connection.execute(text(f"TRUNCATE {tables}, {QUEUE_TABLES} RESTART IDENTITY CASCADE"))
    await engine.dispose()


def postgres_url() -> str:
    """TEST_DATABASE_URL, for a test that uses Postgres: skipped when it isn't set. Fails on CI
    without it (only the Postgres job has a database, and it runs just the tests marked `postgres`,
    so this one lacks the mark), and on several workers (the Postgres tests share one database)."""
    if not TEST_DATABASE_URL:
        if os.environ.get("CI"):
            pytest.fail(
                "This test uses Postgres but isn't marked `postgres`: use the `pg` fixture, "
                "name its file *_postgres.py or add @pytest.mark.postgres",
                pytrace=False,
            )
        pytest.skip("Postgres test: set TEST_DATABASE_URL to run it (see docs/backend/README.md)")
    if int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1")) > 1:
        pytest.fail(
            'Postgres tests share one database, so they run one at a time: leave them out with -m "not postgres" '
            "on several workers, and run them with -m postgres, without -n",
            pytrace=False,
        )
    return TEST_DATABASE_URL


def pg_settings(**changes: Any) -> Settings:
    usual = {
        "files_dir": TEST_SETTINGS.files_dir,
        "demo_tools_by_default": True,
        "undo_files": True,
        "stand_in_model": True,
    }
    return Settings(environment="test", database_url=TEST_DATABASE_URL, _env_file=None, **{**usual, **changes})


@pytest.fixture
async def pg() -> AsyncIterator[Postgres]:
    await _empty_database(postgres_url())
    app = create_app(pg_settings())
    async with app.router.lifespan_context(app), await _client_for(app) as http:
        yield Postgres(client=http, runs=app.state.runs)


async def sign_up(client: httpx.AsyncClient, name: str = "Ali Hassan", email: str = "ali@acme.dev") -> dict[str, Any]:
    response = await client.post("/api/v1/auth/sign-up", json={"name": name, "email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    me: dict[str, Any] = response.json()
    return me


@asynccontextmanager
async def sql_statements(app: FastAPI) -> AsyncIterator[list[str]]:
    """Every SQL statement the app sends while inside the block (to count round trips)."""
    seen: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        seen.append(" ".join(statement.split()))

    engine = app.state.engine.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)
