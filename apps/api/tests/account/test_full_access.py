"""Full access (ADR 0030): a security level that never asks, not even after the run reads outside
text. It is off until an owner raises the organization's ceiling to it; owners and admins give it
to a bot; new bots never start at it, and the Manager's platform tools can't give it."""

import httpx
from sqlalchemy import select

from src.models import ToolExecution
from src.plugins.platform import LevelArgs
from tests.account.test_members import _invite, _sign_in
from tests.conftest import sign_up
from tests.runs.test_handoffs import Org, org  # noqa: F401  (org is a fixture)

ORGS = "/api/v1/orgs"
OWNERS_ONLY = "Only owners can allow Full access."
ADMINS_ONLY = "Only owners and admins can give a bot Full access."


async def _acme(client: httpx.AsyncClient) -> str:
    """Ali owns Acme, Omar is an admin and Sara a member. Ali is signed in; returns the org's path."""
    ali = await sign_up(client, name="Ali", email="ali@acme.dev")
    org_id = ali["organizations"][0]["id"]
    invites = [
        ("Omar", "omar@acme.dev", await _invite(client, org_id, "omar@acme.dev", role="admin")),
        ("Sara", "sara@acme.dev", await _invite(client, org_id, "sara@acme.dev")),
    ]
    for name, email, token in invites:
        client.cookies.clear()
        await sign_up(client, name=name, email=email)
        assert (await client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200
    await _sign_in(client, "ali@acme.dev")
    return f"{ORGS}/{org_id}"


async def test_no_organization_has_full_access_until_an_owner_allows_it(client: httpx.AsyncClient) -> None:
    path = await _acme(client)
    assert (await client.get(path)).json()["maxSecurityLevel"] == "autonomous"
    refused = await client.post(f"{path}/bots", json={"name": "Coder", "securityLevel": "full-access"})
    assert refused.status_code == 400
    assert refused.json()["detail"] == (
        "This organization's highest security level is Autonomous within limits. "
        "Only owners can allow Full access, in Settings → Security."
    )

    await _sign_in(client, "omar@acme.dev")  # an admin
    raised = await client.patch(path, json={"maxSecurityLevel": "full-access"})
    assert (raised.status_code, raised.json()["detail"]) == (403, OWNERS_ONLY)

    await _sign_in(client, "ali@acme.dev")
    assert (await client.patch(path, json={"maxSecurityLevel": "full-access"})).json()["maxSecurityLevel"] == (
        "full-access"
    )
    # An admin sends the settings back unchanged (that isn't raising it) and may lower it.
    await _sign_in(client, "omar@acme.dev")
    saved = await client.patch(path, json={"name": "Acme Labs", "maxSecurityLevel": "full-access"})
    assert saved.status_code == 200, saved.text
    assert (await client.patch(path, json={"maxSecurityLevel": "autonomous"})).status_code == 200


async def test_owners_and_admins_give_a_bot_full_access_and_members_cannot(client: httpx.AsyncClient) -> None:
    path = await _acme(client)
    assert (await client.patch(path, json={"maxSecurityLevel": "full-access"})).status_code == 200
    await _sign_in(client, "sara@acme.dev")  # a member
    hired = await client.post(f"{path}/bots", json={"name": "Coder", "securityLevel": "full-access"})
    assert (hired.status_code, hired.json()["detail"]) == (403, ADMINS_ONLY)
    bot = (await client.post(f"{path}/bots", json={"name": "Coder"})).json()
    raised = await client.patch(f"{path}/bots/{bot['id']}", json={"securityLevel": "full-access"})
    assert (raised.status_code, raised.json()["detail"]) == (403, ADMINS_ONLY)

    await _sign_in(client, "omar@acme.dev")  # an admin
    given = await client.patch(f"{path}/bots/{bot['id']}", json={"securityLevel": "full-access"})
    assert given.status_code == 200 and given.json()["securityLevel"] == "full-access"

    # A member edits the bot (the editor sends the unchanged level back) and may lower it.
    await _sign_in(client, "sara@acme.dev")
    edited = await client.patch(f"{path}/bots/{bot['id']}", json={"name": "Coder 2", "securityLevel": "full-access"})
    assert edited.status_code == 200, edited.text
    lowered = await client.patch(f"{path}/bots/{bot['id']}", json={"securityLevel": "autonomous"})
    assert lowered.status_code == 200 and lowered.json()["securityLevel"] == "autonomous"


async def test_new_bots_never_start_at_full_access(client: httpx.AsyncClient) -> None:
    path = await _acme(client)
    both = await client.patch(path, json={"maxSecurityLevel": "full-access", "defaultSecurityLevel": "full-access"})
    assert both.status_code == 400
    assert both.json()["detail"] == "New bots never start at Full access. Give it to each bot that needs it."
    assert (await client.get(path)).json()["maxSecurityLevel"] == "autonomous"  # nothing changed


def test_the_managers_platform_tools_cannot_give_full_access() -> None:
    levels = LevelArgs.model_json_schema()["properties"]["level"]["enum"]
    assert levels == ["read-only", "ask-before-acting", "autonomous"]


async def test_a_full_access_bot_acts_after_reading_outside_text_without_asking(org: Org) -> None:  # noqa: F811
    assert (await org.client.patch(org.path, json={"maxSecurityLevel": "full-access"})).status_code == 200
    chief = f"{org.path}/bots/{org.bots['chief']}"
    assert (await org.client.patch(chief, json={"securityLevel": "full-access"})).status_code == 200
    send = ("demo.send_email", {"to": "sara@acme.dev", "subject": "Hi"})
    org.model.plans["Chief"] = [("", [("demo.read_inbox", {})]), ("", [send])]

    run_id = await org.send(await org.dm("chief"), "Read my inbox, then email Sara")

    run = await org.run(run_id)
    assert (run.status, run.tainted) == ("succeeded", True)
    assert (await org.client.get(f"{org.path}/approvals?status=all")).json() == []
    async with org.db() as db:
        sent = await db.scalar(
            select(ToolExecution).where(ToolExecution.run_id == run_id, ToolExecution.tool_name == "demo.send_email")
        )
    assert sent is not None and (sent.decision, sent.status) == ("auto", "succeeded")
    assert sent.decision_trace == "level=Full access · risk=external-send · tainted=yes → auto"
