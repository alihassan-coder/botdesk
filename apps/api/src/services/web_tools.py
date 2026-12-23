"""The Web plugin's `WebAccess` (ADR 0038): what `web.search` and `web.read` do for a bot.

A search goes to a service the organization already chose, in this order:

1. its Brave Search connection (the bot's own choice of account, else the organization's);
2. the search built into the provider of the bot's model, then of its backup model;
3. another provider whose key the organization (or the person asking) added, never the server's own key:
   nobody chose to spend that one here. Not for a bot on a custom server: that is often
   a private model, chosen so nothing goes to a company, so only its backup model says otherwise.

The first that answers wins; when none can, the bot is told why and what fixes it.
"""

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx
from botdesk_plugin_sdk import HttpError, NotDone, Retry, ToolContext, ToolResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import utcnow
from src.core.secrets import SecretBox
from src.model_providers import ProviderError
from src.model_providers.web_search import MAX_SEARCHES, WEB_SEARCHERS, Recency, WebAnswer, search_web
from src.models import Bot, BotTool, Connection, Run
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.web import BRAVE_SEARCH
from src.runtime import toolset
from src.runtime.addresses import only_these_addresses
from src.runtime.tool_access import ToolAccessProvider
from src.services import binding_service, browser_service, pricing, provider_service, usage_service, web_page
from src.services.credential_vault import CredentialVault
from src.services.provider_service import ProviderAccess

logger = logging.getLogger(__name__)

# How much of a page one read gives, as the model gets it (JSON, every "<" escaped): with the address
# and the title it stays under the tool pipeline's own limit, which would cut the middle out.
READ_CHARS = 9_000
_ENCODED_CHARS = 10_500

BRAVE_PLUGIN_ID = BRAVE_SEARCH.partition(".")[0]
_BRAVE_FRESHNESS = {"any": "", "day": "pd", "week": "pw", "month": "pm", "year": "py"}
BRAVE_SECONDS = 15.0
# What a search that was sent costs at least, when its answer never came.
ONE_SEARCH = WebAnswer(text="", pages=(), searches=1, input_tokens=0, output_tokens=0)
LINK_YOUR_SOURCES = "If you use any of this, link the page it's from next to it: [its name](its address)."


class WebTools:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        vault: CredentialVault,
        secrets: SecretBox,
        tool_access: Callable[[], ToolAccessProvider],  # built after the registry, which needs this
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._vault = vault
        self._secrets = secrets
        self._tool_access = tool_access
        # Tests replace the network here; by default every page is fetched through the address guard.
        self.transport: httpx.AsyncBaseTransport | None = None

    # web.search

    async def search(self, ctx: ToolContext, *, query: str, recency: Recency) -> ToolResult:
        problems: list[str] = []
        if (brave := await self._brave_connection(ctx)) is not None:
            try:
                return await self._search_with_brave(ctx, brave, query, recency)
            except (NotDone, HttpError) as error:
                problems.append(str(error))
        providers, on_custom_server = await self._providers(ctx, problems)
        for access in providers:
            try:
                return await self._search_with_provider(ctx, access, query, recency)
            except ProviderError as error:
                logger.info("Web search with %s failed for bot %s: %s", access.kind, ctx.bot_id, error)
                problems.append(f"{access.name}: {str(error).rstrip('.')}.")
        if problems:
            raise NotDone(f"The search didn't work. {' '.join(problems)}", retry=Retry.later())
        raise NotDone(self._no_search(on_custom_server), retry=Retry.never())

    async def _brave_connection(self, ctx: ToolContext) -> uuid.UUID | None:
        """The Brave Search account this run may use: the one chosen for the bot, else the organization's."""
        registry = self._tool_access().registry
        if registry.get(BRAVE_SEARCH) is None:
            return None  # the plugin isn't on this server
        async with self._sessionmaker() as db:
            chosen = (await toolset.load(db, registry, ctx.run_id)).connections.get(BRAVE_PLUGIN_ID)
            if chosen is not None:
                return chosen.id
            shared: uuid.UUID | None = await db.scalar(
                select(Connection.id)
                .where(
                    Connection.org_id == ctx.org_id,
                    Connection.connector_id == BRAVE_PLUGIN_ID,
                    Connection.owner_kind == "org",
                    Connection.status == "active",
                )
                .order_by(Connection.created_at)
                .limit(1)
            )
            return shared

    async def _search_with_brave(
        self, ctx: ToolContext, connection_id: uuid.UUID, query: str, recency: Recency
    ) -> ToolResult:
        tools = self._tool_access()
        brave = tools.registry.get(BRAVE_SEARCH)
        assert brave is not None  # it has a connection
        args = brave.spec.args_model(query=query, count=8, freshness=_BRAVE_FRESHNESS[recency])
        async with tools.open_plugin(
            ctx.org_id, BRAVE_PLUGIN_ID, connection_id=connection_id, timeout_seconds=BRAVE_SECONDS
        ) as access:
            found = await brave.spec.handler(args, replace(ctx, http=access.http, connection=access.connection))
        return _search_result(query, found.get("results") or [], searched_with="Brave Search")

    async def _providers(self, ctx: ToolContext, problems: list[str]) -> tuple[list[ProviderAccess], bool]:
        """The providers to ask, in order, and whether the bot's own model is on a custom server. A saved
        key that can't be read is passed over (and told in `problems`)."""
        async with self._sessionmaker() as db:
            model_id, backup_id, requester_id = (
                await db.execute(
                    select(Bot.model_id, Bot.backup_model_id, Run.requester_id)
                    .join(Run, Run.bot_id == Bot.id)
                    .where(Run.id == ctx.run_id, Bot.id == ctx.bot_id, Bot.org_id == ctx.org_id)
                )
            ).one()
            own = _provider_of(model_id or self._settings.default_model_id)
            on_custom_server = own.startswith("custom")
            chosen = (own, _provider_of(backup_id))
            order = [*chosen, *([] if on_custom_server else WEB_SEARCHERS)]
            found = []
            for provider_id in dict.fromkeys(order):
                if provider_id not in WEB_SEARCHERS:
                    continue
                try:
                    access = await provider_service.connection_for(
                        db, ctx.org_id, provider_id, self._settings, self._secrets, requester_id=requester_id
                    )
                except ProviderError as error:
                    problems.append(f"{provider_id}: {str(error).rstrip('.')}.")
                    continue
                if access is not None and (provider_id in chosen or access.source != "env"):
                    found.append(access)
        return found, on_custom_server

    async def _search_with_provider(
        self, ctx: ToolContext, access: ProviderAccess, query: str, recency: Recency
    ) -> ToolResult:
        searcher, now = WEB_SEARCHERS[access.kind], utcnow()
        async with self._sessionmaker() as db:
            budget = await usage_service.check_budget(
                db, org_id=ctx.org_id, bot_id=ctx.bot_id, estimate_usd=MAX_SEARCHES * searcher.usd_per_search, now=now
            )
        if budget.stop:
            raise NotDone(budget.stop, retry=Retry.never())
        async with httpx.AsyncClient(transport=self.transport, follow_redirects=False) as http:
            try:
                answer = await search_web(http, searcher, access.api_key, query, recency, now=now)
            except asyncio.CancelledError:  # Stop, or the call's time limit: the provider charges for it all the same
                await asyncio.shield(self._record(ctx, access, ONE_SEARCH, estimated=True))
                raise
            except ProviderError as error:
                if _may_be_charged(error):
                    await self._record(ctx, access, ONE_SEARCH, estimated=True)
                raise
        await self._record(ctx, access, answer)
        if not answer.searches:
            raise ProviderError("it answered without searching")
        pages = [
            {name: value for name in ("title", "url", "summary", "age") if (value := getattr(page, name))}
            for page in answer.pages
        ]
        return _search_result(query, pages, answer=answer.text, searched_with=access.name)

    async def _record(
        self, ctx: ToolContext, access: ProviderAccess, answer: WebAnswer, *, estimated: bool = False
    ) -> None:
        """The search in the bot's usage and budget: its tokens, and the provider's price per search."""
        searcher = WEB_SEARCHERS[access.kind]
        cost = answer.cost_usd
        if cost is None:
            tokens = pricing.cost_usd(
                pricing.table_price(*searcher.priced_as, at=utcnow()), answer.input_tokens, answer.output_tokens
            )
            cost = (tokens or 0.0) + answer.searches * searcher.usd_per_search
        try:
            async with self._sessionmaker() as db:
                usage_service.record(
                    db,
                    org_id=ctx.org_id,
                    bot_id=ctx.bot_id,
                    run_id=ctx.run_id,
                    provider=access.provider_id,
                    model_id=f"{access.kind}:{searcher.model}",
                    input_tokens=answer.input_tokens,
                    output_tokens=answer.output_tokens,
                    cost_usd=cost,
                    estimated=estimated,
                )
                await db.commit()
        except Exception:  # what was found matters more than its bookkeeping
            logger.exception("Couldn't record a web search's usage for run %s", ctx.run_id)

    def _no_search(self, on_custom_server: bool) -> str:
        """Why this bot can't search, and the quickest things that fix it on this server."""
        key = "add an Anthropic, OpenAI or OpenRouter key in Models & keys"
        if on_custom_server:
            key = "give this bot a backup model from Anthropic, OpenAI or OpenRouter"
        brave = self._tool_access().registry.get(BRAVE_SEARCH) is not None
        fix = f"connect Brave Search in Connect apps, or {key}" if brave else key
        return (
            "This bot can't search the web yet: the AI provider it uses has no web search that bots may use "
            f"(Google Gemini's isn't for bots, by Google's terms). To fix it, an owner or admin can {fix}. "
            "Tell the person so, rather than guessing. You can still read a page whose address you have, with web.read."
        )

    # web.read

    async def read(self, ctx: ToolContext, *, url: str, start: int) -> ToolResult:
        otherwise = await self._when_a_page_needs_more(ctx)
        page = await web_page.read(url, otherwise=otherwise, transport=self.transport)
        part, next_start = _part(page.text, start)
        note = page.note
        if start and not part:
            note = f"The page ends before that: its text is {len(page.text):,} characters long."
        return {
            "title": page.title,
            "url": page.url,
            **({"date": page.date} if page.date else {}),
            "text": part,
            **({"next_start": next_start} if next_start else {}),
            **({"note": note} if note else {}),
        }

    async def _when_a_page_needs_more(self, ctx: ToolContext) -> str:
        """What to do about a page that needs JavaScript or a sign-in: the browser, if this bot has one."""
        async with self._sessionmaker() as db:
            row = (
                await db.execute(
                    select(Bot.computer, BotTool.enabled)
                    .outerjoin(BotTool, (BotTool.bot_id == Bot.id) & (BotTool.plugin_id == BROWSER_PLUGIN_ID))
                    .where(Bot.id == ctx.bot_id, Bot.org_id == ctx.org_id)
                )
            ).first()
            has_browser = (
                row is not None
                and bool(row.enabled)
                and binding_service.fits_computer(BROWSER_PLUGIN_ID, row.computer)
                and await browser_service.launch_for(db, ctx.org_id, ctx.bot_id, self._settings, self._vault)
                is not None
            )
        if has_browser:
            return "Open it with browser.open instead."
        return "Look for the same information on another page, or ask a person to paste it here."


def _may_be_charged(error: ProviderError) -> bool:
    """The provider got the question, and its answer didn't reach us."""
    cause = error.__cause__
    never_sent = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol)
    return isinstance(cause, httpx.TransportError) and not isinstance(cause, never_sent)


def _provider_of(model_id: str) -> str:
    return model_id.partition(":")[0]


def _search_result(query: str, pages: list[dict[str, Any]], *, searched_with: str, answer: str = "") -> ToolResult:
    """The same shape from every service. The addresses are whole: `web.read` takes them as they are. Only the
    pages' own addresses are in it: the bot may open what a search gives it (ADR 0037), and another model wrote
    the answer from the bot's words, so an address only that text has could carry them out."""
    found = [str(page.get("url", "")) for page in pages]
    answer = only_these_addresses(answer, found)
    results = [
        {name: value if name == "url" else only_these_addresses(str(value), found) for name, value in page.items()}
        for page in pages
    ]
    return {
        "query": query,
        **({"answer": answer} if answer else {}),
        "results": results,
        "searched_with": searched_with,
        "note": LINK_YOUR_SOURCES if pages or answer else "Nothing was found. Try other words.",
    }


def _part(text: str, start: int) -> tuple[str, int | None]:
    """The text from `start` that fits one answer, ending between words (an address is never cut in
    two), and where the next part begins (None: that was all)."""
    size = READ_CHARS
    while True:
        end = start + size
        if end < len(text):
            space = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
            end = space if space > start + size // 2 else end
        part = text[start:end]
        if len(json.dumps(part, ensure_ascii=False).replace("<", "\\u003c")) <= _ENCODED_CHARS or size <= 1_000:
            return part.strip(), end if end < len(text) else None
        size = size * 3 // 4  # a page full of quotes and brackets takes more room than its characters
