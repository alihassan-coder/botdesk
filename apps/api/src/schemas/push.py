import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from src.schemas.common import ApiModel


class PushKeysIn(ApiModel):
    p256dh: Annotated[str, Field(max_length=120)]
    auth: Annotated[str, Field(max_length=40)]


class PushDeviceIn(ApiModel):
    """What the browser's `PushSubscription` gives, and what to call the device."""

    endpoint: Annotated[str, Field(max_length=1024)]
    keys: PushKeysIn
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class PushDeviceOut(ApiModel):
    id: uuid.UUID
    name: str
    added_at: datetime
    this_device: bool


class PushKinds(ApiModel):
    approvals: bool
    finished: bool
    stuck: bool


class PushKindsIn(ApiModel):
    """Only what changes."""

    approvals: bool | None = None
    finished: bool | None = None
    stuck: bool | None = None


class PushOut(ApiModel):
    public_key: str
    kinds: PushKinds
    devices: list[PushDeviceOut]


class LookingIn(ApiModel):
    looking: bool
