"""Dependencies routes ask for: the database, the signed-in user, and org access."""

import uuid
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import get_session
from src.core.errors import Forbidden, NotFound, Unauthorized
from src.core.rate_limit import RateLimiter
from src.core.secrets import SecretBox
from src.core.security import is_desktop_token
from src.models import Organization, User
from src.runtime.memory import MemoryService
from src.runtime.runner import RunManager
from src.services import auth_service, organization_service
from src.services.credential_vault import CredentialVault
from src.services.email_service import EmailSender
from src.services.model_catalog import ModelCatalog
from src.services.oauth_flow import OAuth
from src.services.voice_service import SpeechToText

Db = Annotated[AsyncSession, Depends(get_session)]


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(get_settings)]


def get_runs(request: Request) -> RunManager:
    """Starts and stops bot runs, and wakes live streams (one per API process)."""
    runs: RunManager = request.app.state.runs
    return runs


Runs = Annotated[RunManager, Depends(get_runs)]


def get_memory(request: Request) -> MemoryService:
    """What bots remember: the run manager's memory, so runs and the memory screen share one store."""
    runs: RunManager = request.app.state.runs
    return runs.memory


Memory = Annotated[MemoryService, Depends(get_memory)]


def get_email_sender(request: Request) -> EmailSender:
    """Brevo, or the log when there's no key (built at startup; tests swap in a fake)."""
    sender: EmailSender = request.app.state.email
    return sender


Emails = Annotated[EmailSender, Depends(get_email_sender)]


def get_secrets(request: Request) -> SecretBox:
    """Encrypts and decrypts saved provider keys (built from SECRET_KEY at startup)."""
    secrets: SecretBox = request.app.state.secrets
    return secrets


Secrets = Annotated[SecretBox, Depends(get_secrets)]


def get_vault(request: Request) -> CredentialVault:
    """Encrypts connections' credentials (its own key from SECRET_KEY; ADR 0010 §6)."""
    vault: CredentialVault = request.app.state.vault
    return vault


Vault = Annotated[CredentialVault, Depends(get_vault)]


def get_outbound(request: Request) -> httpx.AsyncBaseTransport | None:
    """What replaces the network for calls to other services (tests' `httpx.MockTransport`), or None."""
    outbound: httpx.AsyncBaseTransport | None = request.app.state.outbound
    return outbound


Outbound = Annotated[httpx.AsyncBaseTransport | None, Depends(get_outbound)]


def get_oauth(request: Request) -> OAuth:
    """Signing in with OAuth apps, refreshing and revoking their tokens (services/oauth_flow.py)."""
    oauth: OAuth = request.app.state.oauth
    return oauth


OAuthFlows = Annotated[OAuth, Depends(get_oauth)]


def get_model_catalog(request: Request) -> ModelCatalog:
    """Live model lists from the providers, cached for a few minutes (one per API process)."""
    catalog: ModelCatalog = request.app.state.models
    return catalog


Catalog = Annotated[ModelCatalog, Depends(get_model_catalog)]


def get_voice(request: Request) -> SpeechToText:
    """Speech to text for voice input (ADR 0021), one per API process."""
    voice: SpeechToText = request.app.state.voice
    return voice


Voice = Annotated[SpeechToText, Depends(get_voice)]


def get_limiter(request: Request) -> RateLimiter:
    """Counts attempts on the abuse-prone auth routes (one per API process: ADR 0007)."""
    limiter: RateLimiter = request.app.state.limiter
    return limiter


Limiter = Annotated[RateLimiter, Depends(get_limiter)]


def client_ip(request: Request) -> str:
    """The caller's address. Behind a proxy in FORWARDED_ALLOW_IPS, main.py's ProxyHeadersMiddleware
    has already replaced the proxy's address with the client's from X-Forwarded-For."""
    return request.client.host if request.client else "unknown"


ClientIp = Annotated[str, Depends(client_ip)]


def session_token(request: Request) -> str | None:
    """The session cookie (web), or `Authorization: Bearer <token>` (desktop and mobile)."""
    if token := request.cookies.get(request.app.state.settings.session_cookie_name):
        return token
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" and token else None


async def current_user(request: Request, db: Db) -> User:
    token = session_token(request)
    # A desktop's token never works as a session (ADR 0033): it reaches only the desktop app's routes.
    user = await auth_service.user_for_token(db, token) if token and not is_desktop_token(token) else None
    if user is None:
        raise Unauthorized("Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


@dataclass(frozen=True)
class Access:
    """The organization in the URL, and the signed-in user's role in it."""

    org: Organization
    user: User
    role: str

    def require_admin(self) -> None:
        if self.role not in ("owner", "admin"):
            raise Forbidden("Only owners and admins can do that.")


async def org_access(org_id: uuid.UUID, user: CurrentUser, db: Db) -> Access:
    """Every `/orgs/{org_id}/…` route uses this, so one org's data never leaks into another.
    Non-members get 404 (not 403), so they can't even learn the org exists."""
    found = await organization_service.org_and_role(db, org_id=org_id, user_id=user.id)
    if found is None:
        raise NotFound("Organization not found.")
    org, role = found
    return Access(org=org, user=user, role=role)


OrgAccess = Annotated[Access, Depends(org_access)]
