import uuid

from pydantic import EmailStr, Field, field_validator

from src.core.config import SignUpMode
from src.schemas.common import ApiModel
from src.schemas.organization import OrgOut

MIN_PASSWORD_LENGTH = 8


class SignUpIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)
    # From an invite link (/invite/<token>): the new account joins that organization instead of
    # getting its own. Required when SIGNUP_MODE is invite-only.
    invite_token: str | None = Field(default=None, min_length=1, max_length=256)

    @field_validator("name")
    @classmethod
    def strip_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Tell us your name.")
        return name.strip()


class AuthOptionsOut(ApiModel):
    """What the sign-up screen needs to know before anyone signs in."""

    sign_up_mode: SignUpMode
    # Where providers send people back after signing in (`{API_PUBLIC_URL}/api/v1/oauth/callback`):
    # what an admin registers as the redirect URI when an app needs its own OAuth client.
    oauth_callback_url: str


class SignInIn(ApiModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotPasswordIn(ApiModel):
    email: EmailStr


class ResetPasswordIn(ApiModel):
    """The token from the reset link, and the new password (the same rules as sign-up)."""

    token: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)


class UserOut(ApiModel):
    id: uuid.UUID
    name: str
    email: str
    handle: str
    timezone: str | None = None  # IANA; null until their browser has said it


class MeOut(ApiModel):
    """Who is signed in, and which organizations they belong to."""

    user: UserOut
    organizations: list[OrgOut]
    # This server's worker is only there for work (ADR 0061): a page says "Waking up…" while a message waits for it.
    worker_sleeps: bool = False


class MessageOut(ApiModel):
    message: str


class ProfileUpdate(ApiModel):
    """Only the fields you send change."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    handle: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)  # IANA, the browser's own


class ChangePasswordIn(ApiModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)
