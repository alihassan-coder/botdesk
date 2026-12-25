"""`FileTools` without storage: what a tool makes, as it was handed over."""

import uuid
from typing import Any

from botdesk_plugin_sdk import ToolResult

from src.services.file_history import sha256_of


class KeptFiles:
    data: bytes = b""

    def __init__(self) -> None:
        self.ctx: Any = None  # the makers never look at it

    async def stored(self, _ctx: Any, *, path: str, shared: bool) -> bytes | None:
        return None

    async def save_made(self, _ctx: Any, *, path: str, data: bytes, kind: str, shared: bool) -> ToolResult:
        self.data = data
        return {"path": path, "type": kind, "sha256": sha256_of(data), "id": str(uuid.uuid4())}
