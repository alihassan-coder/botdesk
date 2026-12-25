"""Checks every request passes before any route reads it: the size of its body, and for changes
(POST, PUT, PATCH, DELETE) the site the browser sent it from."""

from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import ValidationError

from src.core.config import Settings
from src.services import voice_service
from tests.conftest import PASSWORD, TEST_SETTINGS, FakeProviders, api_client

MB = 1024 * 1024
# A 1 MB limit, so the tests send small bodies.
SMALL_LIMIT = TEST_SETTINGS.model_copy(update={"request_max_mb": 1})
TOO_BIG = "That request is too big: requests can be up to 1 MB."


async def test_a_body_declared_over_the_limit_is_refused_before_it_is_read(providers: FakeProviders) -> None:
    async with api_client(SMALL_LIMIT, providers) as (_, client):
        response = await client.post(
            "/api/v1/orgs/00000000-0000-0000-0000-000000000000/files",
            files={"file": ("big.bin", b"x" * (MB + 1), "application/octet-stream")},
        )
        assert response.status_code == 413
        assert response.json() == {"detail": TOO_BIG}

        # Under the limit, requests go through as before.
        fine = await client.post(
            "/api/v1/auth/sign-up", json={"name": "Ali", "email": "ali@acme.dev", "password": PASSWORD}
        )
        assert fine.status_code == 201, fine.text


async def test_a_body_without_a_length_is_stopped_once_it_passes_the_limit(providers: FakeProviders) -> None:
    sent = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal sent
        while sent < 5 * MB:  # far past the limit, if nothing stopped it
            sent += 64 * 1024
            yield b" " * (64 * 1024)

    async with api_client(SMALL_LIMIT, providers) as (_, client):
        response = await client.post(
            "/api/v1/auth/sign-in", content=endless(), headers={"Content-Type": "application/json"}
        )
    assert "content-length" not in {name.lower() for name in response.request.headers}
    assert response.status_code == 413
    assert response.json() == {"detail": TOO_BIG}
    assert sent < 2 * MB  # it stopped reading soon after the limit


def test_the_default_limit_fits_the_largest_upload() -> None:
    default = Settings(environment="test", _env_file=None)
    assert default.max_request_bytes > default.file_max_mb * MB
    assert default.max_request_bytes > voice_service.MAX_AUDIO_BYTES
    # Bigger files allowed: the limit grows with them.
    assert Settings(environment="test", file_max_mb=100, _env_file=None).max_request_bytes > 100 * MB


FROM_ANOTHER_SITE = "This request came from another site, so it was refused."


def _account(email: str) -> dict[str, str]:
    return {"name": "Ali", "email": email, "password": PASSWORD}


async def test_a_change_sent_from_another_site_is_refused(client: httpx.AsyncClient) -> None:
    """A page on another site can make a browser send its cookie on a POST (SameSite=Lax lets some
    through); the Origin header says where it came from."""
    foreign = await client.post(
        "/api/v1/auth/sign-up", json=_account("ali@acme.dev"), headers={"Origin": "https://evil.example"}
    )
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": FROM_ANOTHER_SITE}
    hidden = await client.post("/api/v1/auth/sign-up", json=_account("ali@acme.dev"), headers={"Origin": "null"})
    assert hidden.status_code == 403

    # The web app (WEB_ORIGINS), the API's own pages (its docs) and clients that send no Origin
    # (apps, scripts) go through; reading from anywhere is up to CORS, as before.
    web_app = await client.post(
        "/api/v1/auth/sign-up", json=_account("ali@acme.dev"), headers={"Origin": "http://localhost:3000"}
    )
    assert web_app.status_code == 201, web_app.text
    own_docs = await client.post(
        "/api/v1/auth/sign-up", json=_account("sara@acme.dev"), headers={"Origin": "http://localhost:8000"}
    )
    assert own_docs.status_code == 201, own_docs.text
    no_origin = await client.post("/api/v1/auth/sign-up", json=_account("omar@acme.dev"))
    assert no_origin.status_code == 201, no_origin.text
    read = await client.get("/api/v1/auth/me", headers={"Origin": "https://evil.example"})
    assert read.status_code == 200


def test_web_origins_cannot_be_a_wildcard() -> None:
    """The API answers with cookies, so "*" would let every site act as whoever is signed in."""
    with pytest.raises(ValidationError, match="WEB_ORIGINS"):
        Settings(environment="test", web_origins="http://localhost:3000, *", _env_file=None)


def test_an_empty_request_limit_in_the_env_file_means_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # .env.example shows `REQUEST_MAX_MB=` (empty): that's "the default", not a startup error.
    monkeypatch.setenv("REQUEST_MAX_MB", "")
    settings = Settings(environment="test", _env_file=None)
    assert (
        settings.max_request_bytes
        == Settings(environment="test", _env_file=None, request_max_mb=None).max_request_bytes
    )
    with pytest.raises(ValidationError):
        Settings(environment="test", _env_file=None, request_max_mb=0)  # 0 would refuse every upload


def test_the_apis_own_origin_ignores_a_default_port() -> None:
    from src.api.middleware import origin_of

    assert origin_of("https://api.example.com:443/v1") == "https://api.example.com"
    assert origin_of("http://localhost:8000") == "http://localhost:8000"


async def test_an_unexpected_error_is_an_answer_the_web_app_can_read(providers: FakeProviders) -> None:
    """Without the CORS header a browser hides the answer, and people read "Can't reach botdesk"."""

    async def broken() -> None:
        raise RuntimeError("a mistake of ours")

    web = TEST_SETTINGS.allowed_origins[0]
    async with api_client(TEST_SETTINGS, providers) as (app, _):
        app.add_api_route("/api/v1/broken", broken)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)  # as a real server answers
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
            response = await browser.get("/api/v1/broken", headers={"Origin": web})
    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong on our side. Try again in a moment."}
    assert response.headers["access-control-allow-origin"] == web


async def test_a_wrong_request_is_answered_without_what_it_held(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/sign-up", json={"name": "Ali", "email": "no-email", "password": "s3cret"}
    )

    assert response.status_code == 422 and "s3cret" not in response.text
    assert {error["loc"][-1] for error in response.json()["detail"]} == {"email", "password"}
    assert all(set(error) >= {"type", "loc", "msg"} for error in response.json()["detail"])
