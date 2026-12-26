"""Settings → Slack: the organization's keys, and who may do what with them. Never a key in an answer or a log."""

import httpx
import pytest
from sqlalchemy import select

from src.channels.slack.manifest import link
from src.jobs import background
from src.models import AuditEntry, ChannelApp
from src.services import channel_service
from tests.conftest import TEST_SETTINGS, _client_for, sign_up
from tests.support.slack_fake import APP_KEY, BOT_KEY, FakeSlack, app_key
from tests.support.slack_office import KEYS, SlackOffice, slack_office


async def a_member(office: SlackOffice, name: str, email: str) -> httpx.AsyncClient:
    """Somebody the owner invited, signed in on a client of their own."""
    invite = await office.client.post(f"{office.org}/invitations", json={"email": email, "role": "member"})
    assert invite.status_code == 201, invite.text
    token = invite.json()["inviteUrl"].rpartition("/")[2]
    theirs = await _client_for(office.app)
    await sign_up(theirs, name, email)
    joined = await theirs.post("/api/v1/invitations/accept", json={"token": token})
    assert joined.status_code < 300, joined.text
    return theirs


async def test_nothing_is_set_up_at_first() -> None:
    async with slack_office(set_up=False) as office:
        found = (await office.client.get(f"{office.org}/slack")).json()
        assert found == {"makeAppUrl": link(), "app": None, "unavailable": None}
        mine = (await office.client.get(f"{office.org}/slack/me")).json()
        assert (mine["workspace"], mine["account"]) == (None, None)
        assert (await office.client.post(f"{office.org}/slack/me/code")).status_code == 404


async def test_the_keys_are_checked_saved_sealed_and_never_shown(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    async with slack_office(set_up=False) as office:
        response = await office.client.put(f"{office.org}/slack", json={**KEYS, "botKey": f"  {BOT_KEY}\n"})
        assert response.status_code == 200, response.text
        app = response.json()["app"]
        assert (app["workspace"], app["state"], app["people"], app["approvals"]) == ("Acme", "on", 0, True)
        again = await office.client.get(f"{office.org}/slack")
        async with office.app.state.sessionmaker() as db:
            row = (await db.scalars(select(ChannelApp))).one()
            audit = [(entry.action, entry.details) for entry in await db.scalars(select(AuditEntry))]
        everything = response.text + again.text + row.sealed_keys + repr(audit) + caplog.text
        assert BOT_KEY not in everything
        assert APP_KEY not in everything
        assert ("slack.keys_saved", {"workspace": "Acme"}) in audit


@pytest.mark.parametrize(
    ("keys", "says"),
    [
        ({"botKey": "xapp-not-real-1234"}, "That's the app key"),
        ({"appKey": "xoxb-not-real-1234"}, "That's the bot key"),
        ({"botKey": "test-wrong-not-real-1234"}, "doesn't accept this bot key"),
        ({"appKey": "test-wrong-not-real-1234"}, "doesn't accept this app key"),
    ],
)
async def test_a_wrong_key_says_which(keys: dict[str, str], says: str) -> None:
    async with slack_office(set_up=False) as office:
        response = await office.client.put(f"{office.org}/slack", json={**KEYS, **keys})
        assert response.status_code == 400
        assert says in response.json()["detail"]
        assert (await office.client.get(f"{office.org}/slack")).json()["app"] is None


async def test_a_missing_permission_and_no_socket_mode_are_named() -> None:
    async with slack_office(set_up=False) as office:
        office.slack.permissions.discard("files:read")
        response = await office.client.put(f"{office.org}/slack", json=KEYS)
        assert "files:read (reading files)" in response.json()["detail"]
        office.slack.permissions.add("files:read")
        office.slack.trouble["apps.connections.open"].append("missing_scope")
        response = await office.client.put(f"{office.org}/slack", json=KEYS)
        assert "connections:write" in response.json()["detail"]
        office.slack.trouble["auth.test"].append("down")
        assert (await office.client.put(f"{office.org}/slack", json=KEYS)).status_code == 503


async def test_only_owners_and_admins_touch_the_keys() -> None:
    async with slack_office() as office:
        omar = await a_member(office, "Omar", "omar@acme.dev")
        assert (await omar.put(f"{office.org}/slack", json=KEYS)).status_code == 403
        assert (await omar.patch(f"{office.org}/slack", json={"approvals": False})).status_code == 403
        assert (await omar.delete(f"{office.org}/slack")).status_code == 403
        assert (await omar.get(f"{office.org}/slack")).json()["app"]["people"] == 1
        changed = await office.client.patch(f"{office.org}/slack", json={"approvals": False})
        assert changed.json()["app"]["approvals"] is False
        await omar.aclose()


async def test_new_keys_of_the_same_app_keep_everybody_connected() -> None:
    async with slack_office() as office:
        office.slack.bot_key = "test-slack-newer-not-real-1234"
        response = await office.client.put(f"{office.org}/slack", json={**KEYS, "botKey": office.slack.bot_key})
        assert response.json()["app"]["people"] == 1


async def test_an_app_that_is_installed_again_is_the_same_app() -> None:
    """A new installation can bring another bot with another id. Nobody has to connect again for that."""
    async with slack_office(set_up=False) as office:
        slack, url = office.slack, f"{office.org}/slack"
        slack.app_key = app_key("A0BOTDESK")
        keys = {**KEYS, "appKey": slack.app_key}
        assert (await office.client.put(url, json=keys)).status_code == 200
        await office.connect()
        slack.bot_id, slack.bot_user, slack.bot_key = "B0NEWER", "U0NEWER", "test-slack-newer-not-real-1234"
        again = await office.client.put(url, json={**keys, "botKey": slack.bot_key})
        assert again.json()["app"]["people"] == 1
        await office.says("Still me")
        assert len(await office.slack_threads()) == 1
        # Another app in the same workspace isn't.
        slack.app_key = app_key("A0ANOTHER")
        other = await office.client.put(url, json={"botKey": slack.bot_key, "appKey": slack.app_key})
        assert other.json()["app"]["people"] == 0


async def test_a_server_that_sleeps_says_so_before_anybody_makes_an_app() -> None:
    settings = TEST_SETTINGS.model_copy(update={"worker_sleeps": True})
    async with slack_office(settings, set_up=False) as office:
        assert background._channels(office.runs) == []
        found = (await office.client.get(f"{office.org}/slack")).json()
        assert found["unavailable"].startswith("Slack needs a server that's always on")
        assert (await office.client.get(f"{office.org}/slack/me")).json()["unavailable"] == found["unavailable"]
        response = await office.client.put(f"{office.org}/slack", json=KEYS)
        assert (response.status_code, response.json()["detail"]) == (400, found["unavailable"])
        assert office.slack.calls == []


async def test_a_server_that_sleeps_from_now_on_says_that_slack_stopped() -> None:
    async with slack_office() as office:
        office.runs.settings = office.runs.settings.model_copy(update={"worker_sleeps": True})
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], app["problem"]) == ("broken", channel_service.SLEEPS)
        mine = (await office.client.get(f"{office.org}/slack/me")).json()
        assert (mine["working"], mine["unavailable"]) == (False, channel_service.SLEEPS)
        code = await office.client.post(f"{office.org}/slack/me/code")
        assert (code.status_code, code.json()["detail"]) == (400, channel_service.SLEEPS)
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204


async def test_another_app_starts_from_nothing() -> None:
    async with slack_office() as office:
        other = FakeSlack(team_id="T0OTHER", team="Other")
        other.bot_id = "B0OTHER"
        await office.runs.channels.close()
        office.runs.channels.slack.transport = other.transport
        response = await office.client.put(f"{office.org}/slack", json=KEYS)
        assert (response.json()["app"]["workspace"], response.json()["app"]["people"]) == ("Other", 0)


async def test_one_app_serves_one_organization() -> None:
    async with slack_office() as office:
        theirs = await _client_for(office.app)
        them = await sign_up(theirs, "Eve", "eve@other.dev")
        response = await theirs.put(f"/api/v1/orgs/{them['organizations'][0]['id']}/slack", json=KEYS)
        assert response.status_code == 409
        await theirs.aclose()


async def test_removing_it_ends_everything_and_the_key() -> None:
    async with slack_office() as office:
        await office.says("Hello")
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        assert office.slack.bot_key == "revoked"
        assert (await office.client.get(f"{office.org}/slack")).json()["app"] is None
        assert len(await office.slack_threads()) == 1  # the chat stays
