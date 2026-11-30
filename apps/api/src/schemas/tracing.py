"""LangSmith tracing (ADR 0023)."""

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from src.schemas.common import ApiModel

Region = Literal["us", "eu"]
_PROJECT = re.compile(r"^[\w .\-/]+$")


class TracingIn(ApiModel):
    """Set or change the organization's LangSmith tracing. `api_key` is needed the first time and
    when the region changes; left empty otherwise, the saved key stays."""

    api_key: str = Field(default="", max_length=400)
    region: Region = "us"
    project: str = Field(default="botdesk", min_length=1, max_length=100)
    workspace_id: str | None = Field(default=None, max_length=64)
    enabled: bool = True
    hide_contents: bool = False

    @field_validator("project")
    @classmethod
    def _project(cls, value: str) -> str:
        value = value.strip()
        if not value or not _PROJECT.match(value):
            raise ValueError("Use letters, numbers, spaces, dots, dashes, slashes or underscores.")
        return value

    @field_validator("workspace_id")
    @classmethod
    def _workspace(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if value and not re.fullmatch(r"[0-9a-fA-F-]{8,64}", value):
            raise ValueError("A workspace ID looks like 1a2b3c4d-… (copy it from LangSmith's settings).")
        return value or None


class TracingOut(ApiModel):
    """`provider` None: tracing isn't set up. Never the key: its last 4 characters."""

    provider: Literal["langsmith"] | None
    key_hint: str | None
    region: Region
    project: str
    workspace_id: str | None
    enabled: bool
    hide_contents: bool
    checked_at: datetime | None
    # The project in LangSmith's web app.
    project_url: str | None
