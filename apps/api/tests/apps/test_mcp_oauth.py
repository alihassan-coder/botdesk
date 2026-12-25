"""Signing in to an MCP server with OAuth 2.1 (slice 7.3, ADR 0012 §3), end to end on SQLite.

The MCP server is real (the SDK's server side on 127.0.0.1, behind a bearer check that answers
401 with a `WWW-Authenticate` challenge). The authorization server is fake (`FakeAuthServer`,
through `httpx.MockTransport`): Protected Resource Metadata, RFC 8414 metadata, dynamic
registration and a token endpoint that checks PKCE and the `resource`. The browser's trip to the
sign-in page is played by the test; the callback is the real `/api/v1/oauth/callback`.
"""

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import threading
import time
import tracemalloc
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select, update
from starlette.types import ASGIApp, Receive, Scope, Send

from src.core.config import Settings
from src.core.database import utcnow
from src.mcp.client import McpNetwork
from src.mcp.oauth import McpSignInError, is_public_https, parse_challenge, safe_scopes
from src.models import Connection, McpServer, Membership
from src.runtime.runner import RunManager
from src.services.mcp_server_service import McpRuntime
from tests.apps.test_mcp_client import _free_port
from tests.apps.test_mcp_servers import _bind_and_ask, _call, approve_all, transactions_on
from tests.apps.test_oauth import GOOGLE_SETTINGS, Team, acme

ISSUER = "https://auth.example"
SECRET_MARK = "zq9tok"  # every token and client secret here contains it: none may leak


# The MCP server: tools only for a bearer token the authorization server issued.


@dataclass
class Guarded:
    port: int
    accepted: set[str] = field(default_factory=set)
    narrow: set[str] = field(default_factory=set)  # accepted tokens the server says need more scopes
    seen: list[str] = field(default_factory=list)  # Authorization headers that reached it

    @property
    def origin(self) -> str:
        return f"http://mcp.test:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}/mcp"


@pytest.fixture(scope="module")
def guarded() -> Iterator[Guarded]:
    server = MCPServer("botdesk-7-3")

    @server.tool(description="Echoes text.", structured_output=False)
    def echo(text: str) -> str:
        return f"echo: {text}"

    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    state = Guarded(port=_free_port())

    def bearer_only(inner: ASGIApp) -> ASGIApp:
        async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
                auth = headers.get("authorization", "")
                state.seen.append(auth)
                if auth.removeprefix("Bearer ") in state.narrow:  # MCP step-up authorization
                    challenge = 'Bearer error="insufficient_scope", scope="tracker.read tracker.write"'
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 403,
                            "headers": [(b"www-authenticate", challenge.encode())],
                        }
                    )
                    await send({"type": "http.response.body", "body": b""})
                    return
                if auth.removeprefix("Bearer ") not in state.accepted:
                    challenge = (
                        f'Bearer resource_metadata="{state.origin}/.well-known/oauth-protected-resource/mcp", '
                        'scope="tracker.read"'
                    )
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": [(b"www-authenticate", challenge.encode())],
                        }
                    )
                    await send({"type": "http.response.body", "body": b""})
                    return
            await inner(scope, receive, send)

        return wrapped

    uv = uvicorn.Server(uvicorn.Config(bearer_only(app), host="127.0.0.1", port=state.port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not uv.started:
        assert time.monotonic() < deadline, "test MCP server didn't start"
        time.sleep(0.05)
    yield state
    uv.should_exit = True
    thread.join(timeout=5)


# The authorization server.


@dataclass
class FakeAuthServer:
    mcp: Guarded
    registrations: list[dict[str, Any]] = field(default_factory=list)
    token_forms: list[dict[str, str]] = field(default_factory=list)
    token_headers: list[dict[str, str]] = field(default_factory=list)
    codes: dict[str, str] = field(default_factory=dict)  # code → PKCE challenge
    refresh_tokens: set[str] = field(default_factory=set)
    refuse_refresh: bool = False
    issued: int = 0
    metadata_documents: bool = False  # it says it reads Client ID Metadata Documents
    revocation: bool = True  # it has an RFC 7009 revocation endpoint
    revoked: list[dict[str, str]] = field(default_factory=list)

    def sign_in(self, authorize_url: str) -> tuple[str, str]:
        """The person signs in on the authorization server's page: (state, code) come back."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        code = f"code-{len(self.codes)}"
        self.codes[code] = query["code_challenge"]
        return query["state"], code

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"{self.mcp.origin}/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(
                200,
                json={
                    "resource": self.mcp.url,
                    "authorization_servers": [ISSUER],
                    "scopes_supported": ["tracker.read"],
                },
            )
        if url == f"{ISSUER}/.well-known/oauth-authorization-server":
            metadata: dict[str, Any] = {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "registration_endpoint": f"{ISSUER}/register",
                "code_challenge_methods_supported": ["S256"],
                "authorization_response_iss_parameter_supported": True,
            }
            if self.metadata_documents:
                metadata["client_id_metadata_document_supported"] = True
            if self.revocation:
                metadata["revocation_endpoint"] = f"{ISSUER}/revoke"
            return httpx.Response(200, json=metadata)
        if url == f"{ISSUER}/revoke":
            self.revoked.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
            return httpx.Response(200)
        if url == f"{ISSUER}/register":
            self.registrations.append(json.loads(request.content))
            return httpx.Response(201, json={"client_id": "dyn-client"})
        if url == f"{ISSUER}/token":
            return self._token(request)
        return httpx.Response(404)

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.token_forms.append(form)
        self.token_headers.append(dict(request.headers))
        if form.get("resource") != self.mcp.url:
            return httpx.Response(400, json={"error": "invalid_target"})
        if form["grant_type"] == "authorization_code":
            challenge = self.codes.pop(form["code"], None)
            verified = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode()
            if challenge is None or verified.rstrip("=") != challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
        elif self.refuse_refresh or form["refresh_token"] not in self.refresh_tokens:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "token revoked"})
        self.issued += 1
        access, refresh = f"mcp-access-{SECRET_MARK}-{self.issued}", f"mcp-refresh-{SECRET_MARK}-{self.issued}"
        self.mcp.accepted.add(access)
        self.refresh_tokens.add(refresh)
        body = {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": 3600}
        return httpx.Response(200, json=body)


async def _anywhere(host: str) -> list[str]:
    return ["127.0.0.1"]


TEST_NETWORK = McpNetwork(allow_private=True, allow_http=True, resolve=_anywhere)


@asynccontextmanager
async def acme_with_sign_in(
    guarded: Guarded, settings: Settings = GOOGLE_SETTINGS, **fake_options: Any
) -> AsyncIterator[tuple[Team, FakeAuthServer]]:
    guarded.accepted.clear()
    guarded.narrow.clear()
    fake = FakeAuthServer(mcp=guarded, **fake_options)
    async with acme(settings) as team:
        runs: RunManager = team.app.state.runs
        runs.mcp = replace(runs.mcp, network=TEST_NETWORK, oauth_transport=httpx.MockTransport(fake.handle))
        yield team, fake


async def _callback(team: Team, **params: str) -> dict[str, str]:
    response = await team.client.get("/api/v1/oauth/callback", params=params)
    assert response.status_code == 303, response.text
    return {k: v[0] for k, v in parse_qs(urlsplit(response.headers["location"]).query).items()}


async def _signed_in(team: Team, fake: FakeAuthServer, guarded: Guarded, **body: Any) -> dict[str, Any]:
    added = await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url, **body})
    assert added.status_code == 201, added.text
    state, code = fake.sign_in(added.json()["authorizeUrl"])
    assert await _callback(team, state=state, code=code, iss=ISSUER) == {
        "result": "connected",
        "connector": added.json()["pluginId"],
    }
    (server,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
    return await approve_all(team, server)  # the callback page leads to Review tools


# Adding and signing in


async def test_a_server_that_answers_401_is_signed_in_to_and_its_tools_listed(
    guarded: Guarded, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with acme_with_sign_in(guarded) as (team, fake):
        added = await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})

        assert added.status_code == 201, added.text
        body = added.json()
        assert (body["authKind"], body["status"], body["tools"]) == ("oauth", "needs_sign_in", [])
        authorize = urlsplit(body["authorizeUrl"])
        query = {k: v[0] for k, v in parse_qs(authorize.query).items()}
        assert f"{authorize.scheme}://{authorize.netloc}{authorize.path}" == f"{ISSUER}/authorize"
        assert query["client_id"] == "dyn-client"  # registered dynamically: no client id was given
        assert query["code_challenge_method"] == "S256" and query["resource"] == guarded.url
        assert query["scope"] == "tracker.read"  # from the 401's challenge
        assert query["redirect_uri"].endswith("/api/v1/oauth/callback")
        assert fake.registrations[0]["redirect_uris"] == [query["redirect_uri"]]
        assert fake.registrations[0]["token_endpoint_auth_method"] == "none"

        state, code = fake.sign_in(body["authorizeUrl"])
        assert await _callback(team, state=state, code=code, iss=ISSUER) == {
            "result": "connected",
            "connector": body["pluginId"],
        }

        (server,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert server["status"] == "active" and [t["serverName"] for t in server["tools"]] == ["echo"]
        assert fake.token_forms[0]["grant_type"] == "authorization_code"
        assert f"Bearer mcp-access-{SECRET_MARK}-1" in guarded.seen
        async with team.app.state.sessionmaker() as db:
            connection = await db.scalar(select(Connection).where(Connection.connector_id == body["pluginId"]))
            row = await db.scalar(select(McpServer))
        assert connection is not None and connection.owner_kind == "org" and connection.status == "active"
        assert connection.encrypted_secret and SECRET_MARK not in connection.encrypted_secret
        assert row is not None and SECRET_MARK not in json.dumps(row.oauth)
        # No token in an API answer or a log line.
        assert SECRET_MARK not in (await team.client.get(f"{team.org}/mcp-servers")).text
        assert SECRET_MARK not in (await team.client.get(f"{team.org}/connections")).text
        assert SECRET_MARK not in caplog.text


async def test_a_pre_registered_client_skips_registration_and_its_secret_stays_sealed(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        secret = f"client-{SECRET_MARK}"
        server = await _signed_in(team, fake, guarded, oauthClientId="pasted-client", oauthClientSecret=secret)

        assert fake.registrations == []
        assert fake.token_forms[0]["client_id"] == "pasted-client"
        assert fake.token_forms[0]["client_secret"] == secret
        assert SECRET_MARK not in json.dumps(server)
        async with team.app.state.sessionmaker() as db:
            row = await db.scalar(select(McpServer))
        assert row is not None and row.encrypted_auth and secret not in row.encrypted_auth
        assert SECRET_MARK not in json.dumps(row.oauth)

        half = await team.client.post(
            f"{team.org}/mcp-servers", json={"name": "X", "url": guarded.url, "oauthClientSecret": "s"}
        )
        assert half.status_code == 422


# Using and refreshing the token


async def _expire_sign_in(team: Team, plugin_id: str) -> None:
    async with team.app.state.sessionmaker() as db:
        await db.execute(
            update(Connection).where(Connection.connector_id == plugin_id).values(access_expires_at=utcnow())
        )
        await db.commit()


async def test_a_call_sends_the_token_and_an_expiring_one_is_refreshed_first(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)
        plugin = server["pluginId"]
        run = await _bind_and_ask(team, plugin)
        await _expire_sign_in(team, plugin)

        _, outcome = await _call(team, run, f"{plugin}__echo", {"text": "hi"}, level="autonomous")

        assert "echo: hi" in outcome.text
        refresh = fake.token_forms[-1]
        assert refresh["grant_type"] == "refresh_token" and refresh["refresh_token"] == f"mcp-refresh-{SECRET_MARK}-1"
        assert refresh["resource"] == guarded.url
        assert guarded.seen[-1] == f"Bearer mcp-access-{SECRET_MARK}-2"


async def test_a_refused_refresh_needs_reconnecting_and_reconnect_signs_in_again(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)
        plugin = server["pluginId"]
        run = await _bind_and_ask(team, plugin)
        await _expire_sign_in(team, plugin)
        fake.refuse_refresh = True

        _, outcome = await _call(team, run, f"{plugin}__echo", {"text": "hi"}, level="autonomous")

        assert "needs signing in again" in outcome.text
        (listed,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert listed["status"] == "needs_reconnect"
        assert "connection.needs_reconnect" in await team.actions()

        reconnect = await team.client.post(f"{team.org}/mcp-servers/{server['id']}/sign-in")
        assert reconnect.status_code == 200, reconnect.text
        state, code = fake.sign_in(reconnect.json()["authorizeUrl"])
        assert (await _callback(team, state=state, code=code, iss=ISSUER))["result"] == "connected"
        (listed,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert listed["status"] == "active"
        async with team.app.state.sessionmaker() as db:
            rows = list(await db.scalars(select(Connection).where(Connection.connector_id == plugin)))
        assert len(rows) == 1 and rows[0].status == "active"  # the same connection, reconnected
        _, works = await _call(team, run, f"{plugin}__echo", {"text": "again"}, level="autonomous")
        assert "echo: again" in works.text


async def test_a_token_the_server_stops_accepting_needs_reconnecting(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)
        plugin = server["pluginId"]
        run = await _bind_and_ask(team, plugin)
        guarded.accepted.clear()  # revoked on the server's side

        _, outcome = await _call(team, run, f"{plugin}__echo", {"text": "hi"}, level="autonomous")

        assert "needs signing in" in outcome.text
        (listed,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert listed["status"] == "needs_reconnect"


# Who may, and what the callback refuses


async def test_only_owners_and_admins_sign_in_to_a_server(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        added = (await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})).json()
        state, code = fake.sign_in(added["authorizeUrl"])
        await team.sign_in("sara@acme.dev")

        assert (await team.client.post(f"{team.org}/mcp-servers/{added['id']}/sign-in")).status_code == 403
        mine = await team.client.post(f"{team.org}/mcp-servers", json={"name": "M", "url": guarded.url, "signIn": True})
        assert mine.status_code == 403
        # Ali's state isn't Sara's.
        assert (await _callback(team, state=state, code=code, iss=ISSUER)) == {"result": "error", "code": "expired"}


async def test_an_admin_demoted_mid_sign_in_is_forbidden(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        added = (await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})).json()
        state, code = fake.sign_in(added["authorizeUrl"])
        async with team.app.state.sessionmaker() as db:  # Ali loses the role while on the sign-in page
            await db.execute(
                update(Membership).where(Membership.org_id == uuid.UUID(team.org_id)).values(role="member")
            )
            await db.commit()

        assert await _callback(team, state=state, code=code, iss=ISSUER) == {"result": "error", "code": "forbidden"}
        assert fake.token_forms == []  # refused before the code was used


async def test_a_callback_with_a_missing_or_other_issuer_fails(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        added = (await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})).json()
        state, code = fake.sign_in(added["authorizeUrl"])
        assert await _callback(team, state=state, code=code, iss="https://evil.example") == {
            "result": "error",
            "code": "failed",
        }
        again = (await team.client.post(f"{team.org}/mcp-servers/{added['id']}/sign-in")).json()
        state, code = fake.sign_in(again["authorizeUrl"])
        assert (await _callback(team, state=state, code=code))["code"] == "failed"  # it promised `iss`
        assert fake.token_forms == []


# Client registration: a Client ID Metadata Document when it can be used


PUBLIC_SETTINGS = GOOGLE_SETTINGS.model_copy(update={"api_public_url": "https://botdesk.example"})


async def test_a_metadata_document_is_the_client_when_the_server_reads_them_and_the_api_is_public(
    guarded: Guarded,
) -> None:
    async with acme_with_sign_in(guarded, PUBLIC_SETTINGS, metadata_documents=True) as (team, fake):
        added = (await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})).json()

        document_url = f"https://botdesk.example/api/v1/oauth/client-metadata/{added['id']}.json"
        query = {k: v[0] for k, v in parse_qs(urlsplit(added["authorizeUrl"]).query).items()}
        assert query["client_id"] == document_url and fake.registrations == []
        team.client.cookies.clear()  # the authorization server fetches it: no session
        served = await team.client.get(urlsplit(document_url).path)
        assert served.status_code == 200, served.text
        assert served.json() == {
            "client_id": document_url,
            "client_name": "BotDesk",
            "redirect_uris": ["https://botdesk.example/api/v1/oauth/callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
        await team.sign_in("ali@acme.dev")
        state, code = fake.sign_in(added["authorizeUrl"])
        assert (await _callback(team, state=state, code=code, iss=ISSUER))["result"] == "connected"
        assert fake.token_forms[0]["client_id"] == document_url and "client_secret" not in fake.token_forms[0]


async def test_no_metadata_document_for_a_local_api_or_a_server_that_registered(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded, metadata_documents=True) as (team, fake):  # API on http://localhost
        added = (await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})).json()

        assert len(fake.registrations) == 1  # registered dynamically: nobody could fetch a localhost document
        for name in (f"{added['id']}.json", f"{uuid.uuid4()}.json", "nonsense.json", str(added["id"])):
            refused = await team.client.get(f"/api/v1/oauth/client-metadata/{name}")
            assert refused.status_code == 404, name


@pytest.mark.parametrize(
    ("url", "public"),
    [
        ("https://botdesk.example", True),
        ("https://botdesk.example:8443/base", True),
        ("http://botdesk.example", False),
        ("https://localhost:8000", False),
        ("https://api.localhost", False),
        ("https://10.0.0.4", False),
        ("https://8.8.8.8", True),
        ("https://intranet", False),
    ],
)
def test_only_a_public_https_api_address_can_serve_a_metadata_document(url: str, public: bool) -> None:
    assert is_public_https(url) is public


# Revoking at the authorization server


async def test_removing_a_server_revokes_its_sign_in_at_the_authorization_server(
    guarded: Guarded, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)

        removed = await team.client.delete(f"{team.org}/mcp-servers/{server['id']}")

        assert removed.status_code == 204, removed.text
        assert fake.revoked == [
            {"token": f"mcp-refresh-{SECRET_MARK}-1", "token_type_hint": "refresh_token", "client_id": "dyn-client"}
        ]
        async with team.app.state.sessionmaker() as db:
            (connection,) = await db.scalars(select(Connection).where(Connection.connector_id == server["pluginId"]))
        assert connection.status == "revoked" and connection.encrypted_secret is None
        assert SECRET_MARK not in caplog.text


async def test_disconnecting_the_sign_in_revokes_it_and_the_server_needs_signing_in(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)
        plugin = server["pluginId"]
        run = await _bind_and_ask(team, plugin)
        listed = (await team.client.get(f"{team.org}/connections")).json()
        (connection,) = [c for c in listed if c["connectorId"] == plugin]

        assert (await team.client.delete(f"{team.org}/connections/{connection['id']}")).status_code == 204

        assert [r["token"] for r in fake.revoked] == [f"mcp-refresh-{SECRET_MARK}-1"]
        (after,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert after["status"] == "needs_sign_in"
        _, outcome = await _call(team, run, f"{plugin}__echo", {"text": "hi"}, level="autonomous")
        assert "needs signing in again" in outcome.text


async def test_a_server_without_a_revocation_endpoint_is_still_removed(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded, revocation=False) as (team, fake):
        server = await _signed_in(team, fake, guarded)

        assert (await team.client.delete(f"{team.org}/mcp-servers/{server['id']}")).status_code == 204
        assert fake.revoked == [] and (await team.client.get(f"{team.org}/mcp-servers")).json() == []


# More access (403 insufficient_scope): not fixed inside the run


async def test_a_call_that_needs_more_access_fails_and_reconnect_asks_for_the_extra_scopes(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        server = await _signed_in(team, fake, guarded)
        plugin = server["pluginId"]
        run = await _bind_and_ask(team, plugin)
        guarded.narrow.add(f"mcp-access-{SECRET_MARK}-1")

        _, outcome = await _call(team, run, f"{plugin}__echo", {"text": "hi"}, level="autonomous")

        assert "needs more access" in outcome.text and "tracker.write" in outcome.text
        (listed,) = (await team.client.get(f"{team.org}/mcp-servers")).json()
        assert listed["status"] == "needs_reconnect" and "tracker.write" in listed["statusReason"]
        reconnect = (await team.client.post(f"{team.org}/mcp-servers/{server['id']}/sign-in")).json()
        query = {k: v[0] for k, v in parse_qs(urlsplit(reconnect["authorizeUrl"]).query).items()}
        assert query["scope"] == "tracker.read tracker.write"
        state, code = fake.sign_in(reconnect["authorizeUrl"])
        assert (await _callback(team, state=state, code=code, iss=ISSUER))["result"] == "connected"
        _, works = await _call(team, run, f"{plugin}__echo", {"text": "again"}, level="autonomous")
        assert "echo: again" in works.text
        assert "connection.needs_reconnect" in await team.actions()


# The bot's Tools tab: the organization's sign-in is an org-owned account (ADR 0010 §3)


async def test_only_owners_and_admins_switch_a_signed_in_server_on_for_a_bot(guarded: Guarded) -> None:
    async with acme_with_sign_in(guarded) as (team, fake):
        plugin = (await _signed_in(team, fake, guarded))["pluginId"]
        await team.sign_in("sara@acme.dev")
        tab = (await team.client.get(f"{team.org}/bots/{team.bot_id}/tools")).json()["plugins"]
        entry = next(p for p in tab if p["pluginId"] == plugin)
        assert entry["mcp"] == {"toolsWaiting": 0, "problem": None, "orgAccount": True}

        change = {"plugins": [{"pluginId": plugin, "enabled": True, "connectionId": None}]}
        refused = await team.client.put(f"{team.org}/bots/{team.bot_id}/tools", json=change)

        assert refused.status_code == 403
        assert refused.json()["detail"] == (
            "Only owners and admins can switch Tracker on or off for a bot: it uses the organization's sign-in."
        )
        await team.sign_in("ali@acme.dev")
        assert (await team.client.put(f"{team.org}/bots/{team.bot_id}/tools", json=change)).status_code == 200


# Discovery and the SSRF guard, without a server


async def _public(host: str) -> list[str]:
    return ["93.184.216.34"]


def _runtime(handler: Any, *, allow_private: bool = False) -> McpRuntime:
    return McpRuntime(
        vault=cast(Any, None),
        network=McpNetwork(allow_private=allow_private, resolve=_public),
        oauth_transport=httpx.MockTransport(handler),
    )


def _metadata(**overrides: Any) -> dict[str, Any]:
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "code_challenge_methods_supported": ["S256"],
        **overrides,
    }


async def _discover(handler: Any, url: str = "https://mcp.example/mcp", **runtime: Any) -> dict[str, Any]:
    from src.mcp.oauth import Challenge, discover

    rt = _runtime(handler, **runtime)
    async with rt.http() as http:
        return await discover(http, url, Challenge(), rt.guard)


def _serving(prm: dict[str, Any] | None, metadata: dict[str, Any]) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "oauth-protected-resource" in path:
            return httpx.Response(200, json=prm) if prm is not None else httpx.Response(404)
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(200, json=metadata)
        return httpx.Response(404)

    return handle


PRM = {"resource": "https://mcp.example/mcp", "authorization_servers": [ISSUER]}


async def test_discovery_finds_the_authorization_server_and_the_resource() -> None:
    found = await _discover(_serving(PRM, _metadata(registration_endpoint=f"{ISSUER}/register")))

    assert found["issuer"] == ISSUER and found["resource"] == "https://mcp.example/mcp"
    assert found["tokenEndpoint"] == f"{ISSUER}/token" and found["registrationEndpoint"] == f"{ISSUER}/register"


async def test_a_server_without_metadata_is_its_own_authorization_server() -> None:
    found = await _discover(_serving(None, _metadata(issuer="https://mcp.example")))

    assert found["issuer"] == "https://mcp.example" and found["resource"] == "https://mcp.example/mcp"


@pytest.mark.parametrize(
    ("prm", "metadata", "message"),
    [
        ({**PRM, "authorization_servers": ["https://10.0.0.7"]}, _metadata(), "private network"),
        (PRM, _metadata(token_endpoint="http://auth.example/token"), "must be public https"),
        (PRM, _metadata(token_endpoint="https://192.168.1.4/token"), "private network"),
        (PRM, _metadata(issuer="https://other.example"), "another one"),
        (PRM, _metadata(code_challenge_methods_supported=["plain"]), "PKCE"),
        ({**PRM, "resource": "https://other.example/mcp"}, _metadata(), "another address"),
    ],
)
async def test_discovery_refuses_unsafe_or_inconsistent_metadata(
    prm: dict[str, Any], metadata: dict[str, Any], message: str
) -> None:
    with pytest.raises(McpSignInError, match=message):
        await _discover(_serving(prm, metadata))


async def test_a_private_mcp_server_address_is_refused_unless_allowed() -> None:
    with pytest.raises(McpSignInError, match="private network"):
        await _discover(_serving(PRM, _metadata()), "https://10.0.0.5/mcp")
    found = await _discover(
        _serving({**PRM, "resource": "https://10.0.0.5/mcp"}, _metadata()), "https://10.0.0.5/mcp", allow_private=True
    )
    assert found["resource"] == "https://10.0.0.5/mcp"


def test_the_challenge_is_read_from_www_authenticate() -> None:
    challenge = parse_challenge(
        'Bearer error="invalid_token", resource_metadata="https://m.example/.well-known/x", scope="a b"'
    )

    assert challenge.resource_metadata == "https://m.example/.well-known/x"
    assert (challenge.scope, challenge.error) == ("a b", "invalid_token")
    assert parse_challenge('Basic realm="x"').resource_metadata is None
    assert parse_challenge(None).scope is None


def test_only_scope_tokens_from_a_server_are_kept() -> None:
    assert safe_scopes(["a", "b c", 'd"', "e\\", "", "a", 7, "x" * 201, "repo:read"]) == ["a", "repo:read"]
    assert len(safe_scopes([f"s{i}" for i in range(100)])) == 30


async def test_a_revocation_endpoint_on_a_private_network_is_refused() -> None:
    with pytest.raises(McpSignInError, match="private network"):
        await _discover(_serving(PRM, _metadata(revocation_endpoint="https://10.1.2.3/revoke")))


async def test_an_endless_metadata_answer_is_cut_off() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if "oauth-protected-resource" in request.url.path:
            return httpx.Response(200, content=b"{" + b" " * (300 * 1024) + b"}")
        return httpx.Response(404)

    with pytest.raises(McpSignInError, match="far more data"):
        await _discover(handle)


def _sent(body: bytes, encoding: str) -> Any:
    """The sign-in documents' first one, as these bytes with this `Content-Encoding`."""

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "gzip"
        if "oauth-protected-resource" in request.url.path:
            headers = [(b"content-encoding", encoding.encode()), (b"x-made-by", "José".encode())]
            return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))
        answer: httpx.Response = _serving(PRM, _metadata())(request)
        return answer

    return handle


async def test_a_tiny_metadata_answer_that_unpacks_to_a_huge_one_is_cut_off() -> None:
    bomb = gzip.compress(bytes(60_000_000))
    assert len(bomb) < 100_000
    tracemalloc.start()
    try:
        with pytest.raises(McpSignInError, match="far more data"):
            await _discover(_sent(bomb, "gzip"))
        _, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert most < 10_000_000


async def test_packed_and_mislabelled_metadata_is_read() -> None:
    plain = json.dumps(PRM).encode()
    for body, encoding in (
        (gzip.compress(plain), "gzip"),
        (gzip.compress(plain), "x-gzip"),
        (plain, "utf-8"),
        (plain, "gzip"),
    ):
        assert (await _discover(_sent(body, encoding)))["tokenEndpoint"] == f"{ISSUER}/token"


async def test_metadata_that_cant_be_opened_is_said_so() -> None:
    with pytest.raises(McpSignInError, match="packed in a way"):
        await _discover(_sent(b"\x28\xb5", "br"))
    with pytest.raises(McpSignInError, match="damaged"):
        await _discover(_sent(b"\x1f\x8b broken", "gzip"))


async def test_a_server_that_drips_its_answer_is_cut_off_in_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """httpx's timeout is per read: a server sending a byte now and then would hold a request for
    hours. Each sign-in request has a limit for the whole of it."""
    from src.mcp import oauth as mcp_oauth

    async def drip() -> AsyncIterator[bytes]:
        while True:
            await asyncio.sleep(0.05)
            yield b" "

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=drip())

    monkeypatch.setattr(mcp_oauth, "REQUEST_SECONDS", 0.3)
    rt = _runtime(handle)
    found = {"tokenEndpoint": f"{ISSUER}/token", "resource": "https://mcp.example/mcp"}
    async with rt.http() as http:
        with pytest.raises(httpx.TimeoutException, match="took longer than"):
            await mcp_oauth.token_request(http, found, "client", None, {"grant_type": "x"}, rt.guard)


async def test_no_transaction_is_open_while_a_server_is_asked_how_to_sign_in(
    guarded: Guarded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Discovery and registration can take a minute: holding the request's transaction that long
    would leave Postgres idle in transaction and the pool short."""
    from src.mcp import oauth as mcp_oauth

    async with acme_with_sign_in(guarded) as (team, _fake):
        open_now = transactions_on(team.app.state.engine)
        seen: list[int] = []
        real = mcp_oauth.discover

        async def watching(*args: Any, **kwargs: Any) -> dict[str, Any]:
            seen.append(open_now())
            return await real(*args, **kwargs)

        monkeypatch.setattr(mcp_oauth, "discover", watching)
        added = await team.client.post(f"{team.org}/mcp-servers", json={"name": "Tracker", "url": guarded.url})

        assert added.status_code == 201, added.text
        assert seen == [0]
