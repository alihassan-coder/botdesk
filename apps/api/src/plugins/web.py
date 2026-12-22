"""The Web plugin (ADR 0038): a bot reads web pages, with no setup of its own.

- `web.read` fetches a public page or PDF as text. No browser, so it's quick; for pages that need one
  (JavaScript, a sign-in) it says so.

It only reads, and what it returns is outside text: it taints the run (ADR 0004 §5). A page can be
anywhere, so it's `open`: after outside text it asks, unless the address is one the bot was given
(ADR 0037). That's why it takes an address and a number, and no words of the bot's own.

A core plugin like Files; the handlers call `WebAccess`, provided by the app (`services/web_tools.py`).
"""

from typing import Any, Protocol

from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolResult, ToolSpec
from pydantic import BaseModel, Field

WEB_PLUGIN_ID = "web"
# A big PDF takes a while to read.
CALL_TIMEOUT_SECONDS = 60.0


class WebAccess(Protocol):
    async def read(self, ctx: ToolContext, *, url: str, start: int) -> ToolResult: ...


class ReadArgs(BaseModel):
    url: str = Field(min_length=4, max_length=2000, description="The page's whole address, exactly as you found it.")
    start: int = Field(
        default=0, ge=0, lt=1_000_000, description="For long pages: the character to read from (from next_start)."
    )


class _Unavailable:
    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("The web isn't available here.")

    read = _refuse


def manifest(access: WebAccess | None = None) -> PluginManifest:
    web: WebAccess = access or _Unavailable()

    async def read(args: ReadArgs, ctx: ToolContext) -> ToolResult:
        return await web.read(ctx, url=args.url, start=args.start)

    return PluginManifest(
        id=WEB_PLUGIN_ID,
        name="Web",
        version="1.0.0",
        description="Read public web pages and PDFs.",
        tools=(
            ToolSpec(
                name="read",
                title="Read a web page",
                description=(
                    "Read a public web page or PDF: its title, its text and its links. Quicker than a browser; it "
                    "can't sign in or click."
                ),
                args_model=ReadArgs,
                risk="read",
                handler=read,
                egress="open",  # any address: the bot's words can ride in it (ADR 0037)
                idempotent=True,
                untrusted_output=True,
                summarize=lambda args: f"Read {args.url}",
            ),
        ),
        auth=None,
    )
