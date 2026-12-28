"""Small pure pieces: handles, password hashing, settings."""

import asyncio

import pytest
from psycopg.errors import LockNotAvailable
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from src.core import security
from src.core.breaker import NotAnswering
from src.core.config import Settings
from src.core.database import create_engine
from src.core.errors import kind_of
from src.core.handles import make_handle, slugify


def test_slugify() -> None:
    assert slugify("Release Notes!") == "release-notes"
    assert slugify("  ") == "untitled"


def test_make_handle_avoids_taken_ones() -> None:
    assert make_handle("Ali", set()) == "ali"
    assert make_handle("Ali", {"ali", "ali-2"}) == "ali-3"


def test_passwords_hash_and_verify() -> None:
    hashed = security.hash_password("correct-horse")
    assert hashed != "correct-horse"
    assert security.verify_password(hashed, "correct-horse")
    assert not security.verify_password(hashed, "wrong-horse")
    assert not security.verify_password("not-a-hash", "correct-horse")


async def test_password_hashing_leaves_the_event_loop_free() -> None:
    """Argon2 spends tens of milliseconds of CPU on purpose; the async versions spend them in a
    worker thread, so other requests keep going meanwhile."""
    ticks = 0
    hashing = True

    async def other_requests() -> None:
        nonlocal ticks
        while hashing:
            await asyncio.sleep(0)
            ticks += 1

    others = asyncio.create_task(other_requests())
    await asyncio.sleep(0)
    hashed = await security.hash_password_async("correct-horse")
    right = await security.verify_password_async(hashed, "correct-horse")
    wrong = await security.verify_password_async(hashed, "wrong-horse")
    await security.burn_password_check_async("correct-horse")
    hashing = False
    await others

    assert (right, wrong) == (True, False)
    assert not await security.verify_password_async("not-a-hash", "correct-horse")
    assert ticks > 20  # a blocked loop would give the other task a turn or two at most


def test_tokens_are_stored_as_hashes() -> None:
    token = security.new_session_token()
    assert len(token) >= 40
    assert security.hash_token(token) != token
    assert security.hash_token(token) == security.hash_token(token)


def test_neon_urls_get_the_async_driver() -> None:
    settings = Settings(database_url="postgresql://u:p@host/db?sslmode=require", _env_file=None)
    assert settings.sqlalchemy_url == "postgresql+psycopg://u:p@host/db?sslmode=require"
    assert Settings(web_origins="http://a, http://b", _env_file=None).allowed_origins == ["http://a", "http://b"]


async def test_a_log_says_what_went_wrong_without_its_words() -> None:
    engine = create_engine("sqlite+aiosqlite://")
    with pytest.raises(OperationalError) as wrong:
        async with engine.connect() as db:
            await db.execute(text("SELECT :said FROM nowhere"), {"said": "what Sara wrote"})
    await engine.dispose()
    assert "what Sara wrote" in str(wrong.value)
    assert kind_of(wrong.value) == "OperationalError, SQLITE_ERROR"
    assert kind_of(OperationalError("SELECT 1", {}, LockNotAvailable("(sara@acme.dev)"))) == "OperationalError, 55P03"
    away = NotAnswering("no connection to db.example.com")
    assert kind_of(OperationalError("SELECT 1", {}, away)) == "OperationalError, NotAnswering"
    assert kind_of(away) == "NotAnswering"


async def test_seed_creates_the_demo_team_once() -> None:
    from src.core.database import Base, create_engine, create_sessionmaker
    from src.seed import seed

    engine = create_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with create_sessionmaker(engine)() as db:
        first = await seed(db)
        again = await seed(db)
    await engine.dispose()
    assert "user ali@acme.dev" in first
    assert "sara@acme.dev as admin" in first
    assert "bot Chief" in first
    assert again == []
