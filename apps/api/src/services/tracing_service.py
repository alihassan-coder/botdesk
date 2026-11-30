"""LangSmith tracing (ADR 0023): the organization's own key traces its bots' runs.

The key is checked live before it's saved (it lists one project) and sealed by the vault. Runs ask
`Tracers.config_for` for the callbacks and metadata of each stretch they run; nothing is traced for
an organization without tracing on. Tracing never fails a run: a trace that can't be sent is
dropped by the LangSmith client.
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.langchain import LangChainTracer
from langsmith import Client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.database import utcnow
from src.core.errors import BadRequest
from src.model_providers import scrub
from src.models import Bot, TracingSetting
from src.schemas.tracing import Region, TracingIn, TracingOut
from src.services.credential_vault import CredentialVault

logger = logging.getLogger(__name__)

# The only addresses BotDesk sends traces to.
API_URLS: dict[str, str] = {"us": "https://api.smith.langchain.com", "eu": "https://eu.api.smith.langchain.com"}
WEB_URLS: dict[str, str] = {"us": "https://smith.langchain.com", "eu": "https://eu.smith.langchain.com"}
TIMEOUT = httpx.Timeout(15.0, connect=5.0)
NEEDS_KEY = "Paste your LangSmith API key."
NEW_REGION_NEEDS_KEY = "You changed the region, so paste the API key again: a saved key is never sent to a new address."


async def find(db: AsyncSession, org_id: uuid.UUID) -> TracingSetting | None:
    return await db.scalar(select(TracingSetting).where(TracingSetting.org_id == org_id))


def view_of(row: TracingSetting | None) -> TracingOut:
    if row is None:
        return TracingOut(
            provider=None,
            key_hint=None,
            region="us",
            project="botdesk",
            workspace_id=None,
            enabled=False,
            hide_contents=False,
            checked_at=None,
            project_url=None,
        )
    region: Region = "eu" if row.region == "eu" else "us"
    return TracingOut(
        provider="langsmith",
        key_hint=row.key_hint,
        region=region,
        project=row.project,
        workspace_id=row.workspace_id,
        enabled=row.enabled,
        hide_contents=row.hide_contents,
        checked_at=row.checked_at,
        project_url=f"{WEB_URLS[region]}/projects",
    )


def _headers(api_key: str, workspace_id: str | None) -> dict[str, str]:
    headers = {"x-api-key": api_key}
    if workspace_id:
        headers["X-Tenant-Id"] = workspace_id
    return headers


async def check(
    api_key: str, region: Region, workspace_id: str | None, transport: httpx.AsyncBaseTransport | None
) -> None:
    """LangSmith accepts the key (it lists one project): `BadRequest` saying why otherwise."""
    url = f"{API_URLS[region]}/api/v1/sessions"
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as http:
        try:
            response = await http.get(url, params={"limit": "1"}, headers=_headers(api_key, workspace_id))
        except httpx.HTTPError as error:
            raise BadRequest(f"We couldn't reach LangSmith ({type(error).__name__}). Try again.") from None
    if response.status_code in (401, 403):
        raise BadRequest(
            "LangSmith didn't accept that key. Check it's an API key for this region"
            + (" and workspace." if workspace_id else ", and add the workspace ID if the key reaches several.")
        )
    if response.status_code >= 400:
        reason = scrub(response.text or response.reason_phrase, api_key)
        raise BadRequest(f"LangSmith said {response.status_code}: {reason}")


async def save(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    body: TracingIn,
    vault: CredentialVault,
    transport: httpx.AsyncBaseTransport | None = None,
) -> TracingSetting:
    """Check the key live (a new one, or the saved one when the workspace changes), then keep the
    settings. The caller commits."""
    row = await find(db, org_id)
    new_key = body.api_key.strip()
    if not new_key:
        if row is None:
            raise BadRequest(NEEDS_KEY)
        if body.region != row.region:
            raise BadRequest(NEW_REGION_NEEDS_KEY)
    key = new_key or (vault.unseal(row.encrypted_key) if row else "")
    checked = bool(new_key) or row is None or body.workspace_id != row.workspace_id
    if checked:
        await check(key, body.region, body.workspace_id, transport)
    if row is None:
        row = TracingSetting(org_id=org_id, created_by=user_id)
    if new_key:
        row.encrypted_key = vault.seal(new_key)
        row.key_hint = new_key[-4:]
    row.provider = "langsmith"
    row.region = body.region
    row.project = body.project
    row.workspace_id = body.workspace_id
    row.enabled = body.enabled
    row.hide_contents = body.hide_contents
    if checked:
        row.checked_at = utcnow()
    db.add(row)
    return row


# Running


@dataclass(frozen=True)
class _Traced:
    tracer: LangChainTracer
    name: str


class Tracers:
    """Each organization's LangSmith client, built from its saved settings and cached by them (a
    changed key, region, workspace or privacy choice makes a new one). One per process."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], vault: CredentialVault) -> None:
        self.sessionmaker = sessionmaker
        self.vault = vault
        self._clients: dict[str, Client] = {}

    def _client(self, row: TracingSetting) -> Client:
        key = self.vault.unseal(row.encrypted_key)
        slot = hashlib.sha256(f"{key}\0{row.region}\0{row.workspace_id}\0{row.hide_contents}".encode()).hexdigest()
        client = self._clients.get(slot)
        if client is None:
            client = Client(
                api_url=API_URLS["eu" if row.region == "eu" else "us"],
                api_key=key,
                workspace_id=row.workspace_id,
                hide_inputs=row.hide_contents,
                hide_outputs=row.hide_contents,
                tracing_error_callback=lambda error: logger.warning(
                    "LangSmith tracing failed: %s", scrub(str(error), key)
                ),
            )
            self._clients[slot] = client
        return client

    async def config_for(
        self, *, org_id: uuid.UUID, bot_id: uuid.UUID, thread_id: uuid.UUID, run_id: uuid.UUID
    ) -> dict[str, Any]:
        """What to add to a run's RunnableConfig: the organization's tracer, a name and metadata.
        Empty when tracing is off (or can't be read: a run never fails because of tracing)."""
        try:
            async with self.sessionmaker() as db:
                row = await find(db, org_id)
                if row is None or not row.enabled:
                    return {}
                bot_name = await db.scalar(select(Bot.name).where(Bot.id == bot_id)) or "Bot"
            callbacks: list[BaseCallbackHandler] = [LangChainTracer(project_name=row.project, client=self._client(row))]
        except Exception:
            logger.exception("Tracing settings for organization %s couldn't be read; the run isn't traced", org_id)
            return {}
        return {
            "callbacks": callbacks,
            "run_name": f"{bot_name} (BotDesk)",
            "tags": ["botdesk"],
            "metadata": {
                "botdesk_run_id": str(run_id),
                "bot_id": str(bot_id),
                "bot": bot_name,
                "org_id": str(org_id),
                # LangSmith's Threads view groups traces by this: a chat's runs together.
                "thread_id": str(thread_id),
            },
        }

    def flush(self) -> None:
        """At shutdown: send what's buffered."""
        for client in self._clients.values():
            try:
                client.flush()
            except Exception:
                logger.warning("A LangSmith client couldn't flush its traces at shutdown")
