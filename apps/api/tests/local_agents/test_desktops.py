"""Desktops (ADR 0033): a member links their computer from the desktop app, which gets a token of its own.
Only the owner sees, renames or unlinks it. The token works only on the desktop app's own routes (never as a
session), and a session cookie doesn't work there."""

import httpx
import pytest

from src.api.v1.routes import desktops as desktop_routes
from tests.conftest import sign_up
from tests.local_agents.desktops import DESKTOP, DESKTOPS, agent, bearer, link, report


async def test_a_member_links_lists_renames_and_unlinks_a_desktop(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    desktop, token = await link(client)

    assert token.startswith("bdd_") and len(token) > 40
    assert desktop["tokenHint"] == token[-4:]
    shown = {k: desktop[k] for k in ("name", "platform", "appVersion", "online", "lastSeenAt", "agents")}
    assert shown == {
        "name": "Ali's PC",
        "platform": "win32",
        "appVersion": "0.2.0",
        "online": False,
        "lastSeenAt": None,
        "agents": [],
    }
    newer, _ = await link(client, "Work laptop")
    listed = await client.get(DESKTOPS)
    assert [d["id"] for d in listed.json()["desktops"]] == [newer["id"], desktop["id"]]  # newest first
    assert token not in listed.text

    renamed = await client.patch(f"{DESKTOPS}/{desktop['id']}", json={"name": "Ali's desktop"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Ali's desktop"

    assert (await client.delete(f"{DESKTOPS}/{desktop['id']}")).status_code == 204
    assert [d["id"] for d in (await client.get(DESKTOPS)).json()["desktops"]] == [newer["id"]]
    gone = await client.get(DESKTOP, headers=bearer(token))
    assert gone.status_code == 401  # the app forgets the link
    assert gone.json()["detail"] == "This computer isn't linked any more. Link it again in Settings → Local agents."


async def test_only_the_owner_sees_or_changes_a_desktop(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    alis, _ = await link(client)
    client.cookies.clear()
    await sign_up(client, name="Sara", email="sara@acme.dev")

    assert (await client.get(DESKTOPS)).json() == {"desktops": []}
    renamed = await client.patch(f"{DESKTOPS}/{alis['id']}", json={"name": "Mine now"})
    assert renamed.status_code == 404
    assert renamed.json()["detail"] == "That computer isn't linked to your account."
    assert (await client.delete(f"{DESKTOPS}/{alis['id']}")).status_code == 404


async def test_a_member_links_at_most_ten_desktops(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    for number in range(10):
        await link(client, f"PC {number}")

    refused = await client.post(DESKTOPS, json={"name": "PC 11", "platform": "linux", "appVersion": "0.2.0"})

    assert refused.status_code == 409
    assert refused.json()["detail"] == "You can link up to 10 computers. Unlink one first."


async def test_the_desktop_token_works_only_on_the_desktop_routes(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    desktop, token = await link(client)
    client.cookies.clear()

    checked = await client.get(DESKTOP, headers=bearer(token))
    assert checked.status_code == 200, checked.text
    assert (checked.json()["id"], checked.json()["online"]) == (desktop["id"], True)
    assert checked.json()["lastSeenAt"] is not None

    # Never a session: not for the account, an organization, or the people's desktop routes.
    for path in ("/api/v1/auth/me", "/api/v1/orgs", DESKTOPS):
        refused = await client.get(path, headers=bearer(token))
        assert refused.status_code == 401, path


async def test_a_session_cookie_or_a_wrong_token_doesnt_work_on_the_desktop_routes(client: httpx.AsyncClient) -> None:
    me = await sign_up(client)  # signed in: the cookie rides along
    assert me

    assert (await client.get(DESKTOP)).status_code == 401
    assert (await client.get(DESKTOP, headers=bearer("bdd_test-desktop-token-not-real-1234"))).status_code == 401
    session = client.cookies["botdesk_session"]
    assert (await client.get(DESKTOP, headers=bearer(session))).status_code == 401


async def test_the_app_reports_its_tools_and_unknown_ones_are_dropped(client: httpx.AsyncClient) -> None:
    await sign_up(client)
    _, token = await link(client)

    reported = await report(
        client,
        token,
        agent(),
        agent("codex", status="signed_out", name="Codex"),  # not ready: its models aren't kept
        agent("cursor", name="Cursor"),  # an agent BotDesk doesn't know
    )

    assert reported["appVersion"] == "0.2.1"
    assert [(a["id"], a["status"], len(a["models"])) for a in reported["agents"]] == [
        ("claude-code", "ready", 2),
        ("codex", "signed_out", 0),
    ]
    assert reported["agents"][0]["models"] == [{"id": "default", "name": "Default"}, {"id": "sonnet", "name": "Sonnet"}]
    listed = (await client.get(DESKTOPS)).json()["desktops"][0]
    assert listed["agents"] == reported["agents"]

    too_many = await client.put(
        f"{DESKTOP}/agents", json={"appVersion": "0.2.1", "agents": [agent()] * 11}, headers=bearer(token)
    )
    assert too_many.status_code == 422


async def test_a_desktop_is_held_to_its_calls_a_minute(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop_routes, "CALLS_PER_MINUTE", 3)
    await sign_up(client)
    _, token = await link(client)

    for _ in range(3):
        assert (await client.get(DESKTOP, headers=bearer(token))).status_code == 200
    refused = await client.get(DESKTOP, headers=bearer(token))

    assert refused.status_code == 429
    assert refused.headers["Retry-After"]
