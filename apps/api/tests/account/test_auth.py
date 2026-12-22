import httpx
import pytest
from pydantic import SecretStr

from src.core.config import Settings
from tests.conftest import PASSWORD, TEST_SETTINGS, FakeProviders, api_client, sign_up, sql_statements

AUTH = "/api/v1/auth"


async def test_sign_up_signs_you_in_and_creates_your_organization(client: httpx.AsyncClient) -> None:
    me = await sign_up(client, name="Ali Hassan", email="Ali@Acme.dev")

    assert me["user"]["email"] == "ali@acme.dev"  # stored lowercase
    assert me["user"]["handle"] == "ali-hassan"
    assert [(org["name"], org["role"]) for org in me["organizations"]] == [("Ali's team", "owner")]
    assert "botdesk_session" in client.cookies

    response = await client.get(f"{AUTH}/me")
    assert response.status_code == 200
    assert response.json()["user"]["name"] == "Ali Hassan"


async def test_the_session_cookie_is_http_only(client: httpx.AsyncClient) -> None:
    response = await client.post(f"{AUTH}/sign-up", json={"name": "Ali", "email": "ali@acme.dev", "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "secure" not in cookie  # ENVIRONMENT=test: plain http on a developer's machine


async def test_an_unset_environment_runs_as_production(
    monkeypatch: pytest.MonkeyPatch, providers: FakeProviders
) -> None:
    """A server someone forgot to give ENVIRONMENT gets production's HTTPS-only cookie and no
    public API docs: only an explicit development or test relaxes them."""
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    settings = Settings(
        database_url="sqlite+aiosqlite://",
        files_dir=TEST_SETTINGS.files_dir,
        secret_key=SecretStr("test-secret-key-of-32-characters-not-real-1234"),
        _env_file=None,
    )
    async with api_client(settings, providers) as (_, client):
        assert (await client.get("/api/openapi.json")).status_code == 404
        assert (await client.get("/api/docs")).status_code == 404
        response = await client.post(
            f"{AUTH}/sign-up", json={"name": "Ali", "email": "ali@acme.dev", "password": PASSWORD}
        )
    assert response.status_code == 201, response.text
    assert "secure" in response.headers["set-cookie"].lower()


async def test_development_and_test_keep_the_api_docs(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/openapi.json")).status_code == 200


async def test_signing_up_twice_with_one_email_is_refused(client: httpx.AsyncClient) -> None:
    await sign_up(client, email="ali@acme.dev")
    response = await client.post(
        f"{AUTH}/sign-up", json={"name": "Other", "email": "ALI@acme.dev", "password": PASSWORD}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "An account with this email already exists. Sign in instead."


async def test_short_passwords_are_refused(client: httpx.AsyncClient) -> None:
    response = await client.post(f"{AUTH}/sign-up", json={"name": "Ali", "email": "ali@acme.dev", "password": "short"})
    assert response.status_code == 422


async def test_sign_in_with_the_right_password(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    client.cookies.clear()

    response = await client.post(f"{AUTH}/sign-in", json={"email": "ALI@acme.dev", "password": PASSWORD})
    assert response.status_code == 200
    assert (await client.get(f"{AUTH}/me")).status_code == 200


async def test_a_wrong_password_or_unknown_email_gives_the_same_answer(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    client.cookies.clear()

    wrong_password = await client.post(f"{AUTH}/sign-in", json={"email": "ali@acme.dev", "password": "nope-nope"})
    unknown_email = await client.post(f"{AUTH}/sign-in", json={"email": "who@acme.dev", "password": PASSWORD})
    for response in (wrong_password, unknown_email):
        assert response.status_code == 401
        assert response.json()["detail"] == "That email and password don't match."


async def test_sign_out_ends_the_session(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    token = client.cookies["botdesk_session"]

    assert (await client.post(f"{AUTH}/sign-out")).status_code == 204
    # The old token no longer works, even if someone kept a copy.
    response = await client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_apps_can_use_a_bearer_token(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    token = client.cookies["botdesk_session"]
    client.cookies.clear()

    response = await client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


async def test_me_without_signing_in(client: httpx.AsyncClient) -> None:
    response = await client.get(f"{AUTH}/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Sign in to continue."


async def test_forgot_password_never_reveals_who_has_an_account(client: httpx.AsyncClient) -> None:
    await sign_up(client, email="ali@acme.dev")
    known = await client.post(f"{AUTH}/forgot-password", json={"email": "ali@acme.dev"})
    unknown = await client.post(f"{AUTH}/forgot-password", json={"email": "nobody@acme.dev"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


async def test_you_can_change_your_name_and_handle(client: httpx.AsyncClient) -> None:
    await sign_up(client, name="Ali", email="ali@acme.dev")
    me = (await client.patch(f"{AUTH}/me", json={"name": "Ali Hassan", "handle": "alihassan"})).json()
    assert (me["user"]["name"], me["user"]["handle"]) == ("Ali Hassan", "alihassan")


async def test_handles_are_unique_and_tidy(client: httpx.AsyncClient) -> None:
    await sign_up(client, name="Sara", email="sara@acme.dev")
    client.cookies.clear()
    await sign_up(client, name="Ali", email="ali@acme.dev")
    taken = await client.patch(f"{AUTH}/me", json={"handle": "sara"})
    assert taken.status_code == 409
    assert taken.json()["detail"] == "@sara is taken. Try another."
    assert (await client.patch(f"{AUTH}/me", json={"handle": "Not OK"})).status_code == 422


async def test_changing_your_password_signs_out_other_devices(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    laptop = client.cookies["botdesk_session"]
    client.cookies.clear()
    await client.post(f"{AUTH}/sign-in", json={"email": "ali@acme.dev", "password": PASSWORD})
    phone = client.cookies["botdesk_session"]

    wrong = await client.post(
        f"{AUTH}/change-password", json={"currentPassword": "nope", "newPassword": "a-new-password"}
    )
    assert wrong.status_code == 400  # not 401: you are still signed in
    assert wrong.json() == {"detail": "Your current password isn't right."}
    ok = await client.post(
        f"{AUTH}/change-password", json={"currentPassword": PASSWORD, "newPassword": "a-new-password"}
    )
    assert ok.status_code == 200

    client.cookies.clear()  # a cookie would win over the Bearer header
    me_on = {"laptop": laptop, "phone": phone}
    statuses = {
        device: (await client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})).status_code
        for device, token in me_on.items()
    }
    assert statuses == {"laptop": 401, "phone": 200}

    client.cookies.clear()
    old = await client.post(f"{AUTH}/sign-in", json={"email": "ali@acme.dev", "password": PASSWORD})
    new = await client.post(f"{AUTH}/sign-in", json={"email": "ali@acme.dev", "password": "a-new-password"})
    assert (old.status_code, new.status_code) == (401, 200)


async def test_a_new_handle_reads_only_the_handles_like_it(providers: FakeProviders) -> None:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        await sign_up(client, name="Sara Khan", email="sara@acme.dev")
        async with sql_statements(app) as seen:
            me = await sign_up(client, name="Sara Khan", email="sara2@acme.dev")
    assert me["user"]["handle"] == "sara-khan-2"
    assert me["organizations"][0]["slug"] == "sara-s-team-2"
    reads = [s for s in seen if s.startswith(("SELECT users.handle", "SELECT organizations.slug"))]
    assert len(reads) == 2
    assert all(" LIKE " in s for s in reads), reads


async def test_your_browsers_time_zone_is_saved_and_a_made_up_one_refused(client: httpx.AsyncClient) -> None:
    me = await sign_up(client)
    assert me["user"]["timezone"] is None

    saved = await client.patch(f"{AUTH}/me", json={"timezone": "Asia/Karachi"})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["user"]["timezone"], saved.json()["user"]["name"]) == ("Asia/Karachi", me["user"]["name"])

    refused = await client.patch(f"{AUTH}/me", json={"timezone": "Mars/Olympus"})
    assert (refused.status_code, refused.json()["detail"]) == (400, "Unknown time zone: Mars/Olympus.")
    assert (await client.get(f"{AUTH}/me")).json()["user"]["timezone"] == "Asia/Karachi"
