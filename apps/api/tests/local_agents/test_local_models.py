"""A bot's model can be a local agent (`desktop:<agent>/<model>`, ADR 0033). Any member may pick one of the
five known agents, whatever the desktops say today; it can't be the backup. The model and provider lists
show a member's own ready desktop models (under provider `desktop`) to that member only."""

from typing import Any

import httpx

from tests.account.test_member_keys import _team
from tests.account.test_members import _sign_in
from tests.conftest import sign_up
from tests.local_agents.desktops import agent, link, report

ORGS = "/api/v1/orgs"


async def _org(client: httpx.AsyncClient) -> str:
    me = await sign_up(client)
    return f"{ORGS}/{me['organizations'][0]['id']}"


async def test_a_bot_can_work_through_a_local_agent_with_no_key_and_no_desktop(client: httpx.AsyncClient) -> None:
    org = await _org(client)

    made = await client.post(f"{org}/bots", json={"name": "Coder", "modelId": "desktop:claude-code/sonnet"})
    assert made.status_code == 201, made.text
    assert made.json()["modelId"] == "desktop:claude-code/sonnet"

    changed = await client.patch(
        f"{org}/bots/{made.json()['id']}", json={"modelId": "desktop:opencode/opencode/big-pickle"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["modelId"] == "desktop:opencode/opencode/big-pickle"


async def test_an_unknown_local_agent_is_refused(client: httpx.AsyncClient) -> None:
    org = await _org(client)

    refused = await client.post(f"{org}/bots", json={"name": "Coder", "modelId": "desktop:cursor/fast"})

    assert refused.status_code == 400
    assert refused.json()["detail"] == '"cursor" isn\'t a local agent we know.'


async def test_the_backup_model_cant_be_a_local_agent(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    body = {"name": "Coder", "modelId": "desktop:claude-code/sonnet", "backupModelId": "desktop:codex/default"}

    assert (await client.post(f"{org}/bots", json=body)).status_code == 422
    bot = (await client.post(f"{org}/bots", json={"name": "Coder", "modelId": "desktop:claude-code/sonnet"})).json()
    changed = await client.patch(f"{org}/bots/{bot['id']}", json={"backupModelId": "desktop:codex/default"})
    assert changed.status_code == 422


def _desktop_models(listed: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [(m["id"], m["provider"], m["name"]) for m in listed["models"] if m["provider"] == "desktop"]


async def test_the_model_lists_show_a_members_own_desktop_models_to_them_only(client: httpx.AsyncClient) -> None:
    path, _, _ = await _team(client)  # Sara is signed in
    await _sign_in(client, "ali@acme.dev")
    _, token = await link(client)
    await report(
        client,
        token,
        agent(models=[("default", "Default"), ("sonnet", "Sonnet")]),
        agent("codex", status="signed_out", name="Codex"),
    )
    _, second = await link(client, "Work laptop")  # the same tool on two computers: listed once
    await report(client, second, agent(models=[("sonnet", "Sonnet"), ("opus", "Opus")]))

    alis = (await client.get(f"{path}/models")).json()
    assert sorted(_desktop_models(alis)) == [
        ("desktop:claude-code/default", "desktop", "Claude Code · Default"),
        ("desktop:claude-code/opus", "desktop", "Claude Code · Opus"),
        ("desktop:claude-code/sonnet", "desktop", "Claude Code · Sonnet"),
    ]
    assert all(m["pricing"] is None for m in alis["models"] if m["provider"] == "desktop")
    only_desktop = (await client.get(f"{path}/models", params={"provider": "desktop"})).json()
    assert len(only_desktop["models"]) == 3
    providers = {p["id"]: p for p in (await client.get(f"{path}/providers")).json()}
    assert (providers["desktop"]["name"], providers["desktop"]["kind"], providers["desktop"]["connected"]) == (
        "On your computer",
        "desktop",
        True,
    )
    assert providers["desktop"]["keyHint"] is None

    await _sign_in(client, "sara@acme.dev")
    assert _desktop_models((await client.get(f"{path}/models")).json()) == []
    assert "desktop" not in {p["id"] for p in (await client.get(f"{path}/providers")).json()}
