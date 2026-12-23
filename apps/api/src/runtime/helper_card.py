"""What the chat shows of a bot's helpers (ADR 0047): "Reading with 4 helpers", what each one looks for, what
it's reading now and the pages it has read. Live in `helpers_updated` events, then saved with the reply."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from src.runtime.addresses import shortened

HELPERS_UPDATED = "helpers_updated"  # the event that carries the helpers that changed
_TITLE_CHARS = 100

HelperStatus = Literal["working", "done", "failed"]


class PageRead(TypedDict):
    title: str
    url: str


@dataclass
class LiveHelper:
    """One helper while it works."""

    n: int  # which of the call's helpers, from 0
    looking_for: str
    status: HelperStatus = "working"
    now: dict[str, Any] | None = None  # what it's looking up: {"tool", "args"}, the web has the words for it
    pages: list[PageRead] = field(default_factory=list)
    why: str = ""  # why it has nothing, when it failed

    def read(self, title: str, url: str) -> bool:
        """It has read this page. False: it had already."""
        if any(page["url"] == url for page in self.pages):
            return False
        name = " ".join(title.split()) or url.split("://", 1)[-1]
        self.pages.append(PageRead(title=shortened(name, _TITLE_CHARS), url=url))
        return True

    def shown(self) -> dict[str, Any]:
        now = {"now": self.now} if self.now else {}
        return {**_shown(self.n, self.looking_for, self.status, self.pages, self.why), **now}


def _shown(n: int, looking_for: str, status: str, pages: Sequence[Any], why: str) -> dict[str, Any]:
    failed = {"error": why} if why else {}
    return {"n": n, "lookingFor": looking_for, "status": status, "pages": list(pages), **failed}


def helpers_part(execution_id: uuid.UUID, result: Mapping[str, Any]) -> dict[str, Any]:
    """The saved reply's card, from the record of the `web.helpers` call (`helpers.result_of`). `pagesRead`: how
    many pages they read together; the record may not have had room to list them all."""
    helpers = [
        _shown(n, str(h.get("looking_for", "")), str(h.get("status", "done")), h.get("pages") or [], h.get("why", ""))
        for n, h in enumerate(result.get("helpers") or [])
    ]
    counted = {"pagesRead": result["pages_read"]} if "pages_read" in result else {}
    return {"type": "helpers", "id": str(execution_id), "helpers": helpers, **counted}
