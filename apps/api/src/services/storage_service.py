"""The organization's storage provider (ADR 0017 §2): which storage it uses, opening it for a
request or a run, and switching to another (checked with a live write first).

No row means BotDesk's own storage: Local, a folder on this server (`FILES_DIR/<organization id>/`),
or, where the operator turned that off (`LOCAL_FILES=false`), the database (ADR 0039).
S3-compatible storage and Cloudinary keep their keys sealed by the vault.
"""

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import BadRequest
from src.core.url_guard import PRIVATE_NETWORK, UnsafeUrl, check_base_url
from src.models import Bot, ComputerProvider
from src.schemas.file import BuiltInOut, CloudinaryOut, S3In, S3Out, StorageIn, StorageOut
from src.services.credential_vault import CredentialVault
from src.storage import DatabaseStorage, FileStorage, Limits, LocalStorage, S3Location, S3Storage, StorageError
from src.storage.cloudinary import CloudinaryStorage
from src.storage.database import MB

STORAGE = "storage"
LOCAL = "local"
DATABASE = "database"
S3 = "s3"
CLOUDINARY = "cloudinary"
ROOT = "botdesk"

PRIVATE_STORAGE = (
    "That address is on a private network, which this server doesn't allow. "
    "Self-hosting? Set ALLOW_PRIVATE_STORAGE_URLS=true."
)
HTTPS_ONLY = "Use an address that starts with https://."
NEEDS_S3 = "Fill in the bucket's details."
NEEDS_CLOUDINARY = "Fill in the Cloudinary details."
NEEDS_SECRET = "Add the secret access key."  # noqa: S105 - a message, not a password

ROOT_README = (
    "Files your BotDesk bots keep. Each bot has its own folder, named after its @handle; "
    "_shared holds files every bot in the organization can read.\n"
)


@dataclass(frozen=True)
class OrgStorage:
    """An organization's storage, open. `name` tells files' storage apart (`File.storage`)."""

    files: FileStorage
    name: str


async def find(db: AsyncSession, org_id: uuid.UUID) -> ComputerProvider | None:
    return await db.scalar(
        select(ComputerProvider).where(ComputerProvider.org_id == org_id, ComputerProvider.kind == STORAGE)
    )


def database_limits(settings: Settings) -> Limits:
    return Limits(
        file_mb=_database_file_mb(settings),
        org_mb=settings.database_files_quota_mb,
        total_mb=settings.database_files_total_mb,
        hourly_mb=settings.database_writes_mb_per_hour,
        table_mb=settings.database_files_table_max_mb,
    )


def database_storage(db: AsyncSession, org_id: uuid.UUID, settings: Settings) -> DatabaseStorage:
    """The built-in storage in `db`'s transaction: the caller commits what it writes and deletes."""
    return DatabaseStorage(db, org_id, database_limits(settings))


def _database_file_mb(settings: Settings) -> int:
    return min(settings.database_file_max_mb, settings.file_max_mb)


async def largest_file(db: AsyncSession, org_id: uuid.UUID, settings: Settings) -> int:
    """How many bytes one file of this organization may have."""
    row = await find(db, org_id)
    built_in = not settings.local_files and (row is None or row.provider == LOCAL)
    return (_database_file_mb(settings) if built_in else settings.file_max_mb) * MB


def view_of(
    row: ComputerProvider | None, settings: Settings, built_in_bytes: int, *, server_full: bool = False
) -> StorageOut:
    """`built_in_bytes`: what the organization has in the database, shown even after it moved to
    its own storage, as those files stay there."""
    own = LOCAL if settings.local_files else DATABASE
    provider = own if row is None or row.provider == LOCAL else row.provider
    built_in = None
    if provider == DATABASE or built_in_bytes:
        built_in = BuiltInOut(
            used_bytes=built_in_bytes,
            quota_bytes=settings.database_files_quota_mb * MB,
            file_max_bytes=_database_file_mb(settings) * MB,
            server_full=server_full,
        )
    view = StorageOut(
        provider=provider, s3=None, built_in=built_in, local_available=settings.local_files, checked_at=None
    )
    if row is None or row.provider == LOCAL:
        return view
    view.checked_at = row.checked_at
    if row.provider == CLOUDINARY:
        view.cloudinary = CloudinaryOut(cloud_name=row.config["cloud_name"], api_key_hint=row.secret_hint)
        return view
    location = _location(row)
    view.s3 = S3Out(
        endpoint=location.endpoint,
        region=location.region,
        bucket=location.bucket,
        prefix=location.prefix,
        access_key_hint=row.secret_hint,
    )
    return view


async def open_storage(
    row: ComputerProvider | None,
    org_id: uuid.UUID,
    settings: Settings,
    vault: CredentialVault,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    db: AsyncSession,
) -> OrgStorage:
    """The organization's storage, ready to use. The built-in one works in `db`'s transaction.
    `transport` replaces Cloudinary's network in tests."""
    if row is None or row.provider == LOCAL:
        if not settings.local_files:
            return OrgStorage(database_storage(db, org_id, settings), DATABASE)
        return OrgStorage(LocalStorage(Path(settings.files_dir) / str(org_id)), LOCAL)
    if row.provider == CLOUDINARY:
        keys = json.loads(vault.unseal(row.encrypted_secret))
        cloud = row.config["cloud_name"]
        files = CloudinaryStorage(cloud, keys["api_key"], keys["api_secret"], transport=transport)
        return OrgStorage(files, f"{CLOUDINARY}:{cloud}")
    location = _location(row)
    await _check_endpoint(location.endpoint, settings)  # again: where a name points can change
    keys = json.loads(vault.unseal(row.encrypted_secret))
    return OrgStorage(_s3(location, keys["access_key_id"], keys["secret_access_key"], settings), _s3_name(location))


async def choose(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    body: StorageIn,
    settings: Settings,
    vault: CredentialVault,
    bots: list[Bot],
    transport: httpx.AsyncBaseTransport | None = None,
) -> ComputerProvider | None:
    """Switch the organization to this storage once a live write, read and delete works, and lay
    out its folders (`botdesk/`, one per bot, `_shared`). The caller commits. Returns the row, or
    None for BotDesk's own storage (no row): Local, or the database where Local is off."""
    existing = await find(db, org_id)
    if body.provider in (LOCAL, DATABASE):
        if settings.local_files:  # the database has no folders to lay out, and nothing to check
            storage = await open_storage(None, org_id, settings, vault, db=db)
            await _prepare(storage.files, bots)
        if existing is not None:
            await db.delete(existing)
        return None

    if body.provider == CLOUDINARY:
        return await _choose_cloudinary(db, existing, org_id, user_id, body, vault, bots, transport)
    if body.s3 is None:
        raise BadRequest(NEEDS_S3)
    secret = body.s3.secret_access_key or _saved_secret(existing, S3, "secret_access_key", vault)
    location = S3Location(
        bucket=body.s3.bucket, region=body.s3.region, endpoint=body.s3.endpoint.rstrip("/"), prefix=body.s3.prefix
    )
    await _check_endpoint(location.endpoint, settings)
    await _prepare(_s3(location, body.s3.access_key_id, secret, settings), bots)

    row = existing or ComputerProvider(org_id=org_id, kind=STORAGE, created_by=user_id)
    row.provider = S3
    row.config = _config(body.s3)
    row.encrypted_secret = vault.seal(json.dumps({"access_key_id": body.s3.access_key_id, "secret_access_key": secret}))
    row.secret_hint = body.s3.access_key_id[-4:]
    row.checked_at = utcnow()
    db.add(row)
    return row


async def _prepare(storage: FileStorage, bots: list[Bot]) -> None:
    """Check it works, then make the folders people will see: `botdesk/`, one per bot, `_shared`."""
    try:
        await storage.check()
        await storage.put(f"{ROOT}/README.txt", ROOT_README.encode(), content_type="text/plain")
        for bot in bots:
            readme = f"Files {bot.name} (@{bot.handle}) keeps.\n"
            await storage.put(f"{ROOT}/{bot.handle}/README.txt", readme.encode(), content_type="text/plain")
        shared = b"Files every bot in the organization can read.\n"
        await storage.put(f"{ROOT}/_shared/README.txt", shared, content_type="text/plain")
    except StorageError as error:
        raise BadRequest(str(error)) from None


async def _choose_cloudinary(
    db: AsyncSession,
    existing: ComputerProvider | None,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    body: StorageIn,
    vault: CredentialVault,
    bots: list[Bot],
    transport: httpx.AsyncBaseTransport | None,
) -> ComputerProvider:
    if body.cloudinary is None:
        raise BadRequest(NEEDS_CLOUDINARY)
    given = body.cloudinary
    secret = given.api_secret or _saved_secret(existing, CLOUDINARY, "api_secret", vault)
    await _prepare(CloudinaryStorage(given.cloud_name, given.api_key, secret, transport=transport), bots)

    row = existing or ComputerProvider(org_id=org_id, kind=STORAGE, created_by=user_id)
    row.provider = CLOUDINARY
    row.config = {"cloud_name": given.cloud_name}
    row.encrypted_secret = vault.seal(json.dumps({"api_key": given.api_key, "api_secret": secret}))
    row.secret_hint = given.api_key[-4:]
    row.checked_at = utcnow()
    db.add(row)
    return row


def _saved_secret(existing: ComputerProvider | None, provider: str, field: str, vault: CredentialVault) -> str:
    """The secret saved for this provider, when the form left it out to keep it."""
    if existing is None or existing.provider != provider:
        raise BadRequest(NEEDS_SECRET)
    secret: str = json.loads(vault.unseal(existing.encrypted_secret))[field]
    return secret


async def _check_endpoint(endpoint: str, settings: Settings) -> None:
    """Empty is AWS itself. Anything else: https, and public unless ALLOW_PRIVATE_STORAGE_URLS."""
    if not endpoint:
        return
    allow_private = settings.allow_private_storage_urls
    if not allow_private and httpx.URL(endpoint).scheme != "https":
        raise BadRequest(HTTPS_ONLY)
    try:
        await check_base_url(endpoint, allow_private=allow_private)
    except UnsafeUrl as error:
        raise BadRequest(PRIVATE_STORAGE if error.message == PRIVATE_NETWORK else error.message) from None


def _s3(location: S3Location, access_key_id: str, secret_access_key: str, settings: Settings) -> S3Storage:
    return S3Storage(
        location,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        allow_private=settings.allow_private_storage_urls,
    )


def _location(row: ComputerProvider) -> S3Location:
    config = row.config
    return S3Location(
        bucket=config["bucket"],
        region=config["region"],
        endpoint=config.get("endpoint", ""),
        prefix=config.get("prefix", ""),
    )


def _config(s3: S3In) -> dict[str, str]:
    return {"endpoint": s3.endpoint.rstrip("/"), "region": s3.region, "bucket": s3.bucket, "prefix": s3.prefix}


def _s3_name(location: S3Location) -> str:
    return f"s3:{location.describe()}"
