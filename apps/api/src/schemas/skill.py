import uuid
from datetime import datetime

from pydantic import Field

from src.schemas.common import ApiModel


class SkillFileOut(ApiModel):
    path: str
    size_bytes: int


class SkillFileTextOut(SkillFileOut):
    """A file of a skill besides SKILL.md, with its text: what a bot reads when the instructions point to it."""

    contents: str


class SkillOut(ApiModel):
    """A skill in the organization's library (ADR 0025)."""

    id: uuid.UUID
    name: str
    description: str
    source: str  # "custom" | "skills.sh"
    source_ref: str | None  # skills.sh: "owner/repo/skill"
    files: list[SkillFileOut]
    bot_ids: list[uuid.UUID]  # the bots it's switched on for
    created_at: datetime
    updated_at: datetime


class SkillDetailOut(SkillOut):
    instructions: str  # SKILL.md without its frontmatter
    other_files: list[SkillFileTextOut]  # every other file, with its text


class SkillIn(ApiModel):
    """A new skill written here: its name, when to use it, and what to do."""

    name: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=1024)
    instructions: str = Field(min_length=1, max_length=100_000)


class SkillUpdate(ApiModel):
    description: str | None = Field(default=None, min_length=1, max_length=1024)
    instructions: str | None = Field(default=None, min_length=1, max_length=100_000)
    bot_ids: list[uuid.UUID] | None = None  # the bots it's switched on for (all of them)


class FoundSkillOut(ApiModel):
    """A skill on skills.sh, as its search lists it."""

    ref: str  # "owner/repo/skill": what to preview and import
    name: str
    source: str  # "owner/repo"
    installs: int


class SkillPreviewOut(ApiModel):
    """A skills.sh skill before it's imported: every file, and the hash the import must match."""

    ref: str
    name: str
    description: str
    instructions: str
    files: list[SkillFileOut]
    other_files: list[
        SkillFileTextOut
    ]  # every file besides SKILL.md, with its text: all of it is read before importing
    hash: str
    taken: bool  # the library already has a skill by this name


class SkillPreviewIn(ApiModel):
    ref: str = Field(min_length=3, max_length=300)


class SkillImportIn(ApiModel):
    ref: str = Field(min_length=3, max_length=300)
    hash: str = Field(min_length=1, max_length=128)


class BotSkillsIn(ApiModel):
    skill_ids: list[uuid.UUID]
