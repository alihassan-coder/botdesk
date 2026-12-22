"""The Web plugin's `WebAccess` (ADR 0038): what `web.read` does for a bot, and what it says when a page
can't be read this way."""

import json

import httpx
from botdesk_plugin_sdk import ToolContext, ToolResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.models import Bot, BotTool
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.services import binding_service, browser_service, web_page
from src.services.credential_vault import CredentialVault

# How much of a page one read gives, as the model gets it (JSON, every "<" escaped): with the address
# and the title it stays under the tool pipeline's own limit, which would cut the middle out.
READ_CHARS = 9_000
_ENCODED_CHARS = 10_500


class WebTools:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, vault: CredentialVault
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._vault = vault
        # Tests replace the network here; by default every connection goes through the address guard.
        self.transport: httpx.AsyncBaseTransport | None = None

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
