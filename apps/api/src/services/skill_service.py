"""Skills (ADR 0025): the organization's library of know-how in the Agent Skills folder format,
which bots have which, skills.sh (search, preview, import) and what a run reads.

A skill is a folder of text files, `SKILL.md` first: YAML frontmatter (`name`, `description`)
then the instructions. Owners and admins change the library; any member switches skills on for a
bot, as they edit its instructions. Callers own the transaction.
"""

import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
import yaml
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Conflict, NotFound
from src.models import Bot, BotSkill, Skill
from src.runtime.skills import SkillCard
from src.schemas.skill import (
    FoundSkillOut,
    SkillDetailOut,
    SkillFileOut,
    SkillFileTextOut,
    SkillOut,
    SkillPreviewOut,
)

SKILLS_SH = "https://skills.sh"
TIMEOUT = httpx.Timeout(20.0)
SKILL_FILE = "SKILL.md"
MAX_SKILL_BYTES = 512 * 1024  # all of a skill's files together
MAX_FILES = 100
MAX_FRONTMATTER_CHARS = 8 * 1024  # name, description and a few more keys: plenty
# A skills.sh answer is read up to here: 512 KB of files, JSON-escaped, fits with room to spare.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
SEARCH_LIMIT = 30

_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_REF = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.:-]+$")
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)

NOT_FOUND = "That skill isn't in your library."
NAME_RULE = "A skill's name is lowercase letters, digits and hyphens, like copywriting or ship-a-fix (64 at most)."
UNREACHABLE = "We couldn't reach skills.sh. Try again in a moment."
CHANGED_MEANWHILE = "Someone changed these skills at the same moment. Try again."
TOO_BIG = f"That skill is bigger than {MAX_SKILL_BYTES // 1024} KB, more than BotDesk keeps for one skill."


def is_ref(ref: str) -> bool:
    """A skills.sh skill's id, "owner/repo/skill": three plain names (no "." or ".." parts)."""
    return bool(_REF.match(ref)) and len(ref) <= 300 and all(part.strip(".") for part in ref.split("/"))


# The SKILL.md format


@dataclass(frozen=True)
class SkillText:
    """What SKILL.md says: its frontmatter (every key, kept as it was), name, description and instructions."""

    meta: dict[str, Any]
    name: str
    description: str
    instructions: str


class _PlainYaml(yaml.SafeLoader):
    """YAML without aliases: a skill's frontmatter comes from outside, and aliases let a few lines
    expand into gigabytes ("billion laughs"). Frontmatter never needs them."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("aliases aren't allowed in a skill's frontmatter")
        return super().compose_node(parent, index)


def _frontmatter(text: str) -> dict[str, Any]:
    if len(text) > MAX_FRONTMATTER_CHARS:
        return {}
    try:
        loaded = yaml.load(text, Loader=_PlainYaml)  # noqa: S506 - a SafeLoader without aliases
    except yaml.YAMLError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def parse_skill_md(text: str) -> SkillText:
    """SKILL.md split into its frontmatter and its instructions. No frontmatter, or frontmatter that
    isn't plain YAML (or is too long): no name and no description, and the whole text is the instructions."""
    match = _FRONTMATTER.match(text)
    meta = _frontmatter(match.group(1)) if match else {}
    body = text[match.end() :] if match and meta else text
    return SkillText(
        meta=meta,
        name=str(meta.get("name") or "").strip(),
        description=" ".join(str(meta.get("description") or "").split()),
        instructions=body.strip(),
    )


def skill_md(meta: dict[str, Any], instructions: str) -> str:
    """SKILL.md from its frontmatter and instructions."""
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1_000_000).strip()
    return f"---\n{front}\n---\n\n{instructions.strip()}\n"


def _check_name(name: str) -> str:
    if not _NAME.match(name) or len(name) > 64:
        raise BadRequest(NAME_RULE)
    return name


def _checked_files(files: Sequence[Any]) -> list[dict[str, str]]:
    """A skill's files, safe to keep: relative paths inside the folder, text, SKILL.md at its root
    (first), at most MAX_FILES and MAX_SKILL_BYTES together."""
    kept: dict[str, str] = {}
    for item in files:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("path"), str)
            or not isinstance(item.get("contents"), str)
        ):
            continue
        path = _relative_path(item["path"])
        if path:
            kept[path] = item["contents"]
    if SKILL_FILE not in kept:
        raise BadRequest("That isn't a skill: it has no SKILL.md.")
    if len(kept) > MAX_FILES:
        raise BadRequest(f"That skill has more than {MAX_FILES} files, more than BotDesk keeps for one skill.")
    if sum(len(contents.encode()) for contents in kept.values()) > MAX_SKILL_BYTES:
        raise BadRequest(
            f"That skill is bigger than {MAX_SKILL_BYTES // 1024} KB, more than BotDesk keeps for one skill."
        )
    return [
        {"path": SKILL_FILE, "contents": kept.pop(SKILL_FILE)},
        *({"path": p, "contents": c} for p, c in kept.items()),
    ]


def _relative_path(path: str) -> str | None:
    """A path inside the skill's folder ("references/voice.md", "./a.md" → "a.md"); None for one
    that leaves it, is absolute or is empty."""
    parts = [part for part in path.replace("\\", "/").split("/") if part != "."]
    if not parts or not parts[0] or ":" in parts[0] or any(part in ("", "..") for part in parts):
        return None
    return "/".join(parts)


def _skill_text(skill: Skill) -> SkillText:
    return parse_skill_md(next((f["contents"] for f in skill.files if f["path"] == SKILL_FILE), ""))


def _other_files(files: Sequence[dict[str, str]]) -> list[SkillFileTextOut]:
    return [
        SkillFileTextOut(path=f["path"], size_bytes=len(f["contents"].encode()), contents=f["contents"])
        for f in files
        if f["path"] != SKILL_FILE
    ]


def _file_outs(files: Sequence[dict[str, str]]) -> list[SkillFileOut]:
    return [SkillFileOut(path=f["path"], size_bytes=len(f["contents"].encode())) for f in files]


# The library


def skill_out(skill: Skill, bot_ids: Sequence[uuid.UUID]) -> SkillOut:
    return SkillOut(
        id=skill.id,
        name=skill.name,
        description=skill.description,
        source=skill.source,
        source_ref=skill.source_ref,
        files=_file_outs(skill.files),
        bot_ids=list(bot_ids),
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    )


def skill_detail_out(skill: Skill, bot_ids: Sequence[uuid.UUID]) -> SkillDetailOut:
    return SkillDetailOut(
        **skill_out(skill, bot_ids).model_dump(),
        instructions=_skill_text(skill).instructions,
        other_files=_other_files(skill.files),
    )


async def bots_of(db: AsyncSession, skill_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Which bots each skill is switched on for."""
    rows = await db.execute(select(BotSkill.skill_id, BotSkill.bot_id).where(BotSkill.skill_id.in_(skill_ids)))
    found: dict[uuid.UUID, list[uuid.UUID]] = {skill_id: [] for skill_id in skill_ids}
    for skill_id, bot_id in rows:
        found[skill_id].append(bot_id)
    return found


async def library(db: AsyncSession, org_id: uuid.UUID) -> list[Skill]:
    """The organization's skills, by name."""
    return list(await db.scalars(select(Skill).where(Skill.org_id == org_id).order_by(Skill.name)))


async def get(db: AsyncSession, org_id: uuid.UUID, skill_id: uuid.UUID) -> Skill:
    skill = await db.get(Skill, skill_id)
    if skill is None or skill.org_id != org_id:
        raise NotFound(NOT_FOUND)
    return skill


async def _flush(db: AsyncSession, conflict: str) -> None:
    """Write now; a clash with a change someone made at the same moment (a name just taken, a skill
    just removed, the same switch saved twice) is a Conflict to try again, not a server error."""
    try:
        await db.flush()
    except IntegrityError:
        raise Conflict(conflict) from None


async def _name_taken(db: AsyncSession, org_id: uuid.UUID, name: str) -> bool:
    found = await db.scalar(select(Skill.id).where(Skill.org_id == org_id, Skill.name == name))
    return found is not None


async def create(
    db: AsyncSession, *, org_id: uuid.UUID, created_by: uuid.UUID, name: str, description: str, instructions: str
) -> Skill:
    """A skill written here: SKILL.md made from its name, description and instructions."""
    name = _check_name(name.strip())
    if await _name_taken(db, org_id, name):
        raise Conflict(f"Your library already has a skill called {name}.")
    description = " ".join(description.split())
    files = [{"path": SKILL_FILE, "contents": skill_md({"name": name, "description": description}, instructions)}]
    skill = Skill(
        org_id=org_id, name=name, description=description, files=files, source="custom", created_by=created_by
    )
    db.add(skill)
    await _flush(db, f"Your library already has a skill called {name}.")
    return skill


async def update(
    db: AsyncSession,
    skill: Skill,
    *,
    description: str | None = None,
    instructions: str | None = None,
    bot_ids: Sequence[uuid.UUID] | None = None,
) -> Skill:
    """Change what it says (its other frontmatter and files stay), or which bots have it."""
    if description is not None or instructions is not None:
        text = _skill_text(skill)
        meta = {**text.meta, "name": skill.name}
        if description is not None:
            meta["description"] = skill.description = " ".join(description.split())
        body = instructions if instructions is not None else text.instructions
        skill.files = [
            {"path": SKILL_FILE, "contents": skill_md(meta, body)},
            *(f for f in skill.files if f["path"] != SKILL_FILE),
        ]
    if bot_ids is not None:
        bots = await _org_bots(db, skill.org_id, bot_ids)
        # One change to a skill's bots at a time (Postgres): the second waits, then replaces.
        await db.execute(select(Skill.id).where(Skill.id == skill.id).with_for_update())
        await db.execute(delete(BotSkill).where(BotSkill.skill_id == skill.id))
        db.add_all(BotSkill(org_id=skill.org_id, bot_id=bot_id, skill_id=skill.id) for bot_id in bots)
    await _flush(db, CHANGED_MEANWHILE)
    return skill


async def remove(db: AsyncSession, skill: Skill) -> None:
    """Out of the library, and off every bot that had it."""
    await db.delete(skill)
    await db.flush()


async def _org_bots(db: AsyncSession, org_id: uuid.UUID, bot_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    wanted = list(dict.fromkeys(bot_ids))
    found = set(await db.scalars(select(Bot.id).where(Bot.org_id == org_id, Bot.id.in_(wanted))))
    if len(found) != len(wanted):
        raise NotFound("Some of those bots aren't in this organization.")
    return wanted


# A bot's skills


async def skill_ids_of_bot(db: AsyncSession, bot_id: uuid.UUID) -> list[uuid.UUID]:
    return list(await db.scalars(select(BotSkill.skill_id).where(BotSkill.bot_id == bot_id)))


async def set_bot_skills(db: AsyncSession, bot: Bot, skill_ids: Sequence[uuid.UUID]) -> None:
    """Exactly these skills of the library, switched on for this bot."""
    wanted = list(dict.fromkeys(skill_ids))
    found = set(await db.scalars(select(Skill.id).where(Skill.org_id == bot.org_id, Skill.id.in_(wanted))))
    if len(found) != len(wanted):
        raise NotFound("Some of those skills aren't in your library.")
    # One change to a bot's skills at a time (Postgres): the second waits, then replaces.
    await db.execute(select(Bot.id).where(Bot.id == bot.id).with_for_update())
    await db.execute(delete(BotSkill).where(BotSkill.bot_id == bot.id))
    db.add_all(BotSkill(org_id=bot.org_id, bot_id=bot.id, skill_id=skill_id) for skill_id in wanted)
    await _flush(db, CHANGED_MEANWHILE)


# What a run reads


async def cards_of_bot(db: AsyncSession, bot_id: uuid.UUID) -> list[SkillCard]:
    """The bot's skills, by name, as its system prompt lists them."""
    rows = await db.execute(
        select(Skill.name, Skill.description)
        .join(BotSkill, BotSkill.skill_id == Skill.id)
        .where(BotSkill.bot_id == bot_id)
        .order_by(Skill.name)
    )
    return [SkillCard(name=name, description=description) for name, description in rows]


@dataclass(frozen=True)
class SkillFile:
    """A file of one of a bot's skills, as `read_skill` reads it."""

    contents: str
    other_files: list[str]  # the skill's files besides SKILL.md, by path


async def read(db: AsyncSession, bot_id: uuid.UUID, name: str, path: str | None) -> SkillFile | None:
    """A file of one of this bot's skills (by name, read now: a skill switched off mid-run isn't read):
    its instructions (SKILL.md without the frontmatter) when `path` is empty, else that file.
    None: the bot has no such skill, or it has no such file."""
    skill = await db.scalar(
        select(Skill).join(BotSkill, BotSkill.skill_id == Skill.id).where(BotSkill.bot_id == bot_id, Skill.name == name)
    )
    if skill is None:
        return None
    others = [f["path"] for f in skill.files if f["path"] != SKILL_FILE]
    wanted = _relative_path(path) if path else SKILL_FILE
    if wanted == SKILL_FILE:
        return SkillFile(contents=_skill_text(skill).instructions, other_files=others)
    contents = next((f["contents"] for f in skill.files if f["path"] == wanted), None)
    return SkillFile(contents=contents, other_files=others) if contents is not None else None


# skills.sh


async def search(query: str, transport: httpx.AsyncBaseTransport | None) -> list[FoundSkillOut]:
    """skills.sh's search for `query`, most installed first as it ranks them, at most SEARCH_LIMIT."""
    query = " ".join(query.split())[:100]
    if not query:
        return []
    data = await _get_json(f"{SKILLS_SH}/api/search", {"q": query}, transport)
    found = []
    for item in data.get("skills") or []:
        ref = str(item.get("id") or "") if isinstance(item, dict) else ""
        if not is_ref(ref):
            continue
        source = str(item.get("source") or ref.rsplit("/", 1)[0])
        installs = item.get("installs")
        found.append(
            FoundSkillOut(
                ref=ref,
                name=str(item.get("name") or ref.rsplit("/", 1)[1]),
                source=source,
                installs=installs if isinstance(installs, int) else 0,
            )
        )
    return found[:SEARCH_LIMIT]


@dataclass(frozen=True)
class Downloaded:
    ref: str
    files: list[dict[str, str]]
    hash: str
    text: SkillText

    @property
    def name(self) -> str:
        """Its frontmatter's name; else its skills.sh slug, made to fit the naming rule."""
        name = self.text.name.lower() if _NAME.match(self.text.name.lower()) else ""
        if not name:
            name = re.sub(r"[^a-z0-9]+", "-", self.ref.rsplit("/", 1)[1].lower()).strip("-")
        return name[:64].strip("-")


async def download(ref: str, transport: httpx.AsyncBaseTransport | None) -> Downloaded:
    """Every file of a skills.sh skill ("owner/repo/skill"), checked like any skill."""
    if not is_ref(ref):
        raise BadRequest("That isn't a skills.sh skill (owner/repo/skill).")
    owner, repo, slug = ref.split("/", 2)
    url = f"{SKILLS_SH}/api/download/{quote(owner, safe='')}/{quote(repo, safe='')}/{quote(slug, safe='')}"
    data = await _get_json(url, None, transport, missing=f"skills.sh has no skill {ref}.")
    files = _checked_files(data.get("files") or [])
    return Downloaded(ref=ref, files=files, hash=str(data.get("hash") or ""), text=parse_skill_md(files[0]["contents"]))


async def preview(
    db: AsyncSession, org_id: uuid.UUID, ref: str, transport: httpx.AsyncBaseTransport | None
) -> SkillPreviewOut:
    found = await download(ref, transport)
    return SkillPreviewOut(
        ref=ref,
        name=found.name,
        description=found.text.description,
        instructions=found.text.instructions,
        files=_file_outs(found.files),
        other_files=_other_files(found.files),
        hash=found.hash,
        taken=await _name_taken(db, org_id, found.name),
    )


async def import_skill(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    created_by: uuid.UUID,
    ref: str,
    expected_hash: str,
    transport: httpx.AsyncBaseTransport | None,
) -> Skill:
    """The skill as it was previewed (downloaded again; refused if it changed since), into the library."""
    found = await download(ref, transport)
    if found.hash != expected_hash:
        raise Conflict("This skill changed on skills.sh since you previewed it. Preview it again.")
    name = _check_name(found.name)
    if await _name_taken(db, org_id, name):
        raise Conflict(f"Your library already has a skill called {name}.")
    skill = Skill(
        org_id=org_id,
        name=name,
        description=found.text.description or f"Imported from skills.sh ({ref}).",
        files=found.files,
        source="skills.sh",
        source_ref=ref,
        source_hash=found.hash,
        created_by=created_by,
    )
    db.add(skill)
    await _flush(db, f"Your library already has a skill called {name}.")
    return skill


async def _get_json(
    url: str, params: dict[str, str] | None, transport: httpx.AsyncBaseTransport | None, *, missing: str | None = None
) -> dict[str, Any]:
    """skills.sh's JSON answer, read no further than MAX_RESPONSE_BYTES."""
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as http:
        try:
            async with http.stream("GET", url, params=params, headers={"User-Agent": "BotDesk"}) as response:
                if response.status_code == 404 and missing:
                    raise NotFound(missing)
                if response.status_code != 200:
                    raise BadRequest(f"skills.sh answered {response.status_code}. Try again in a moment.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise BadRequest(TOO_BIG)
        except httpx.HTTPError:
            raise BadRequest(UNREACHABLE) from None
    try:
        data = json.loads(body)
    except ValueError:
        raise BadRequest(UNREACHABLE) from None
    return data if isinstance(data, dict) else {}
