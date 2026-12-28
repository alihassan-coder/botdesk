"""Shared steps for the local agents tests: linking a desktop, and what its app reports and sends."""

from typing import Any

import httpx

DESKTOPS = "/api/v1/desktops"
DESKTOP = "/api/v1/desktop"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def agent(
    agent_id: str = "claude-code",
    *,
    status: str = "ready",
    models: list[tuple[str, str]] | None = None,
    name: str = "Claude Code",
) -> dict[str, Any]:
    """One `LocalAgentOut`, as the app reports it."""
    ready = status == "ready"
    return {
        "id": agent_id,
        "name": name,
        "version": "2.1.347" if status != "not_installed" else None,
        "status": status,
        "detail": "Signed in with your Claude plan" if ready else None,
        "signInCommand": "claude",
        "usesApiKey": False,
        "models": [{"id": m, "name": n} for m, n in (models or [("default", "Default"), ("sonnet", "Sonnet")])],
    }


async def link(client: httpx.AsyncClient, name: str = "Ali's PC") -> tuple[dict[str, Any], str]:
    """Settings → Local agents → Use this computer: the desktop and its token (shown this once)."""
    response = await client.post(DESKTOPS, json={"name": name, "platform": "win32", "appVersion": "0.2.0"})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body["desktop"], body["token"]


async def report(
    client: httpx.AsyncClient, token: str, *agents: dict[str, Any], app_version: str = "0.2.1"
) -> dict[str, Any]:
    """The app reports the tools it found."""
    response = await client.put(
        f"{DESKTOP}/agents", json={"appVersion": app_version, "agents": list(agents)}, headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    out: dict[str, Any] = response.json()
    return out


async def ready_desktop(client: httpx.AsyncClient, name: str = "Ali's PC") -> tuple[dict[str, Any], str]:
    """A linked desktop that has Claude Code ready, and its token."""
    _, token = await link(client, name)
    return await report(client, token, agent()), token
