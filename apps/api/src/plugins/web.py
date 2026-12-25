"""The Web plugin (ADR 0038): a bot searches the web and reads pages, with no setup of its own.

- `web.search` uses the organization's Brave Search key when there is one, else the search built into
  the AI provider whose key the bot already uses. One tool, the same on every provider.
- `web.read` fetches a public page, PDF or Office file as text. No browser, so it's quick; for pages that need one
  (JavaScript, a sign-in) it says so.
- `web.helpers` sends out helpers that read at the same time, each on its own part of a big question
  (ADR 0047). The run's graph does it (`runtime/graph/helpers.py`), never its handler.

All only read, and what they return is outside text: it taints the run (ADR 0004 §5). A search goes to
the service the organization chose, so it's `fixed`; a page can be anywhere, so it's `open`: after outside
text it asks, unless the address is one the bot was given (ADR 0037). That's why `web.read` takes an
address and a number, and no words of the bot's own.

A core plugin like Files; the handlers call `WebAccess`, provided by the app (`services/web_tools.py`).
"""

from typing import Any, Protocol

from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolResult, ToolSpec
from pydantic import BaseModel, Field

from src.model_providers.web_search import Recency

WEB_PLUGIN_ID = "web"
WEB_SEARCH = "web.search"
WEB_READ = "web.read"
WEB_HELPERS = "web.helpers"
BRAVE_SEARCH = "brave-search.search"  # plugins/brave-search: what `web.search` uses when it's connected
# A search is a whole small model call at the provider, and a big PDF takes a while to read.
CALL_TIMEOUT_SECONDS = 60.0
HELPERS_AT_ONCE = 4

HELPERS_DESCRIPTION = (
    "Send out 2 to 4 helpers that read at the same time, each on its own part of a big question, and get back "
    "what each one found with the pages it's from. Use it when the answer needs many pages and splits into parts "
    "that don't depend on each other: comparing several products, places or companies, or one question with "
    "several sides. Don't use it for one fact, one page, a small follow-up, or anything a few searches of your "
    "own would settle: every helper costs the person about as much as a whole answer. Give each helper a "
    "different part, and don't look that part up yourself as well. Then write one answer from what they bring, "
    "with their links, and say what stayed unclear."
)


class WebAccess(Protocol):
    async def search(self, ctx: ToolContext, *, query: str, recency: Recency) -> ToolResult: ...
    async def read(self, ctx: ToolContext, *, url: str, start: int) -> ToolResult: ...


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=400, description="What to look for, in a few words or a question.")
    recency: Recency = Field(default="any", description="Only pages from the past day, week, month or year.")


class ReadArgs(BaseModel):
    url: str = Field(min_length=4, max_length=2000, description="The page's whole address, exactly as you found it.")
    start: int = Field(
        default=0, ge=0, lt=1_000_000, description="For long pages: the character to read from (from next_start)."
    )


class HelperBrief(BaseModel):
    looking_for: str = Field(
        min_length=2,
        max_length=80,
        description='What this helper looks for, in a few words, for the people in the chat: "Xero: price in the UK".',
    )
    task: str = Field(
        min_length=10,
        max_length=1500,
        description=(
            "The helper's whole job, so it makes sense on its own (it sees nothing of this chat): what to find "
            "out, for whom, where and when it applies, and what to bring back, like figures, dates and links. "
            "Write an address only as it was given to you."
        ),
    )


class HelpersArgs(BaseModel):
    helpers: list[HelperBrief] = Field(
        min_length=2, max_length=HELPERS_AT_ONCE, description="One for each part of the question."
    )


async def _never_called(_args: Any, _ctx: ToolContext) -> ToolResult:
    raise RuntimeError(f"{WEB_HELPERS} is handled by the run's graph, never by its handler.")


# The same tool wherever a Web plugin is made (the scored jobs' pretend web has it too).
HELPERS_SPEC = ToolSpec(
    name="helpers",
    title="Read with helpers",
    description=HELPERS_DESCRIPTION,
    args_model=HelpersArgs,
    risk="read",
    handler=_never_called,
    idempotent=True,
    untrusted_output=True,
    gives_addresses=True,  # only addresses the helpers were given themselves (`runtime/helpers.py`)
    summarize=lambda args: f"Read with {len(args.helpers)} helpers",
)


class _Unavailable:
    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("The web isn't available here.")

    search = read = _refuse


def manifest(access: WebAccess | None = None) -> PluginManifest:
    web: WebAccess = access or _Unavailable()

    async def search(args: SearchArgs, ctx: ToolContext) -> ToolResult:
        return await web.search(ctx, query=args.query, recency=args.recency)

    async def read(args: ReadArgs, ctx: ToolContext) -> ToolResult:
        return await web.read(ctx, url=args.url, start=args.start)

    return PluginManifest(
        id=WEB_PLUGIN_ID,
        name="Web",
        version="1.0.0",
        description="Search the web and read public pages and PDFs.",
        tools=(
            ToolSpec(
                name="search",
                title="Search the web",
                description=(
                    "Search the web for anything current or that you aren't sure of. You get what was found and the "
                    "pages it's from; read a page with web.read before you rely on its details. When you use "
                    "something from the web, link its page right there, as [its name](its address)."
                ),
                args_model=SearchArgs,
                risk="read",
                handler=search,
                idempotent=True,
                untrusted_output=True,
                gives_addresses=True,
                summarize=lambda args: f'Search the web for "{args.query}"',
            ),
            ToolSpec(
                name="read",
                title="Read a web page",
                description=(
                    "Read a public web page, PDF or Office file: its title, its text and its links. Quicker than a browser; it "
                    "can't sign in or click."
                ),
                args_model=ReadArgs,
                risk="read",
                handler=read,
                egress="open",  # any address: the bot's words can ride in it (ADR 0037)
                idempotent=True,
                untrusted_output=True,
                gives_addresses=True,
                summarize=lambda args: f"Read {args.url}",
            ),
            HELPERS_SPEC,
        ),
        auth=None,
    )
