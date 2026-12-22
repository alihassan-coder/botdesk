"""A pretend web and mailbox for tests: a search and a page reader that say they give addresses (as the real
web tools do), an inbox that doesn't, and a post that always asks."""

from typing import Any

from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolSpec
from pydantic import BaseModel


class SearchArgs(BaseModel):
    query: str


class ReadArgs(BaseModel):
    url: str
    offset: int = 0


class MailArgs(BaseModel):
    id: str = ""


class PostArgs(BaseModel):
    text: str


class Net:
    """`results` answers a search (by its query), `mail` the inbox; `opened` is every address read, in order."""

    def __init__(self) -> None:
        self.results: dict[str, Any] = {}
        self.mail: Any = "Nothing new."
        self.opened: list[str] = []

    def manifest(self) -> PluginManifest:
        async def search(args: SearchArgs, _ctx: ToolContext) -> dict[str, Any]:
            return {"query": args.query, "results": self.results.get(args.query, [])}

        async def read(args: ReadArgs, _ctx: ToolContext) -> dict[str, Any]:
            self.opened.append(args.url)
            return {"url": args.url, "text": "A page."}

        async def inbox(_args: MailArgs, _ctx: ToolContext) -> dict[str, Any]:
            return {"mail": self.mail}

        async def post(args: PostArgs, _ctx: ToolContext) -> dict[str, Any]:
            return {"posted": args.text}

        return PluginManifest(
            id="net",
            name="Net",
            version="1",
            description="A pretend web.",
            tools=(
                ToolSpec(
                    name="search",
                    title="Search",
                    description="Searches the web.",
                    args_model=SearchArgs,
                    risk="read",
                    handler=search,
                    untrusted_output=True,
                    gives_addresses=True,
                ),
                ToolSpec(
                    name="read",
                    title="Read a page",
                    description="Reads a page.",
                    args_model=ReadArgs,
                    risk="read",
                    handler=read,
                    egress="open",
                    untrusted_output=True,
                    gives_addresses=True,
                ),
                ToolSpec(
                    name="inbox",
                    title="Read mail",
                    description="Reads the inbox.",
                    args_model=MailArgs,
                    risk="read",
                    handler=inbox,
                    untrusted_output=True,
                ),
                ToolSpec(
                    name="post",
                    title="Post",
                    description="Posts a text.",
                    args_model=PostArgs,
                    risk="external-send",
                    handler=post,
                ),
            ),
        )
