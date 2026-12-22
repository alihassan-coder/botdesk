"""Pictures a run's model looks at (ADR 0018): which ones a call shows, and their bytes made small.

A run and its saved steps only ever hold a reference (a file's id, in a tool's recorded result or in the
chat message it was attached to). The bytes are read from the organization's storage when a call is made,
so checkpoints stay small and a run that carries on after a restart still sees them.
"""

import asyncio
import base64
import io
import logging
import uuid
from collections import OrderedDict
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.errors import AppError
from src.models import File, Message, ToolExecution
from src.services import file_service, storage_service
from src.services.credential_vault import CredentialVault

logger = logging.getLogger(__name__)

PICTURE_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"})
PICTURE = "picture"  # the field of a tool's result that holds the file's id
# The tools whose result shows a picture. Only these are believed: any other tool's (an MCP server's) is data.
PICTURE_TOOLS = frozenset({"files.read", "browser.screenshot", "computer.screenshot"})

LATEST_MESSAGES = 10  # of a chat, whose attached pictures a model is shown

LONG_SIDE = 1568  # pixels: what models look at; anything larger costs more and is scaled down anyway
_MAX_PIXELS = 25_000_000  # to decode at once (a JPEG is decoded at a smaller scale first)
_PICTURE_SECONDS = 15.0
_KEPT = 24  # small pictures kept in memory: a run shows the same ones at every step


@dataclass(frozen=True)
class Attached:
    file_id: uuid.UUID
    path: str


def is_picture(content_type: str) -> bool:
    return content_type.split(";")[0].strip().lower() in PICTURE_TYPES


async def from_tools(
    db: AsyncSession, run_id: uuid.UUID, call_ids: Collection[str], *, limit: int
) -> dict[str, uuid.UUID]:
    """{tool call id: file} for the run's latest `limit` calls (of these) that gave a picture, oldest first."""
    rows = await db.execute(
        select(ToolExecution.tool_call_id, ToolExecution.result)
        .where(
            ToolExecution.run_id == run_id,
            ToolExecution.tool_call_id.in_(call_ids),
            ToolExecution.tool_name.in_(PICTURE_TOOLS),
            ToolExecution.status == "succeeded",
        )
        .order_by(ToolExecution.created_at.desc())
    )
    found = [(call_id, file_id) for call_id, result in rows if (file_id := _uuid((result or {}).get(PICTURE)))]
    return dict(reversed(found[:limit]))


async def attached(db: AsyncSession, thread_id: uuid.UUID, bot_id: uuid.UUID) -> list[Attached]:
    """The pictures attached to the chat's latest messages that this bot may read (the shared ones and
    its own), oldest first."""
    messages = await db.scalars(
        select(Message.parts)
        .where(Message.thread_id == thread_id)
        .order_by(Message.created_at.desc())
        .limit(LATEST_MESSAGES)
    )
    found: dict[uuid.UUID, Attached] = {}  # one attached twice counts once, where it was last
    for parts in messages:
        for part in reversed(parts):
            if part.get("type") != "file" or not is_picture(str(part.get("contentType", ""))):
                continue
            file_id = _uuid(part.get("fileId"))
            if file_id is not None and part.get("botId") in (None, str(bot_id)):
                found.setdefault(file_id, Attached(file_id, str(part.get("path", ""))))
    return list(found.values())[::-1]


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


class Pictures:
    """Reads pictures from the organization's storage and makes them small. One per app, for its cache."""

    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, vault: CredentialVault
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._vault = vault
        self._made: OrderedDict[tuple[uuid.UUID, str], str] = OrderedDict()  # (file, its content) → base64 JPEG
        # (organization, model) that turned out not to take pictures: a custom server's, or a new one.
        self.refused_by: set[tuple[uuid.UUID, str]] = set()

    async def load(self, org_id: uuid.UUID, bot_id: uuid.UUID, file_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
        """{file: a JPEG in base64}. One that's gone, isn't this bot's to read, or can't be opened is left
        out: a picture never stops a reply."""
        async with self._sessionmaker() as db:
            files = list(
                await db.scalars(
                    select(File).where(
                        File.org_id == org_id,
                        File.id.in_(file_ids),
                        or_(File.bot_id.is_(None), File.bot_id == bot_id),
                    )
                )
            )
            loaded = {file.id: self._made[key] for file in files if (key := (file.id, file.sha256)) in self._made}
            missing = [file for file in files if file.id not in loaded]
            if not missing:
                return loaded
            try:
                row = await storage_service.find(db, org_id)
                storage = await storage_service.open_storage(row, org_id, self._settings, self._vault)
            except AppError as error:
                logger.info("Pictures of org %s can't be read: %s", org_id, error.message)
                return loaded
        for file in missing:
            try:
                data = await file_service.read(storage, file)
                small = await asyncio.wait_for(asyncio.to_thread(_small_jpeg, data), _PICTURE_SECONDS)
            except Exception as error:
                logger.info("Picture %s can't be shown: %s", file.id, error)
                continue
            loaded[file.id] = self._made[(file.id, file.sha256)] = small
        while len(self._made) > _KEPT:
            self._made.popitem(last=False)
        return loaded


def _small_jpeg(data: bytes) -> str:
    """Upright, at most LONG_SIDE on its long side, on white where it was see-through."""
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF", "BMP")) as opened:
        opened.draft("RGB", (LONG_SIDE, LONG_SIDE))  # a JPEG: decode it near this size
        if opened.width * opened.height > _MAX_PIXELS:
            raise ValueError(f"{opened.width} x {opened.height} is too large")
        picture = ImageOps.exif_transpose(opened)
        picture.thumbnail((LONG_SIDE, LONG_SIDE))
        if picture.has_transparency_data:
            picture = picture.convert("RGBA")
            on_white = Image.new("RGBA", picture.size, "white")
            on_white.alpha_composite(picture)
            picture = on_white
        out = io.BytesIO()
        picture.convert("RGB").save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode("ascii")
