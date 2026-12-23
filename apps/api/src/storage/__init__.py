"""Where bots keep their files (ADR 0017 §3): one small interface, one adapter per kind of storage.

- `LocalStorage`: a folder on the BotDesk server.
- `DatabaseStorage`: the built-in one for a server without a lasting disk (ADR 0039).
- `S3Storage`: any S3-compatible service (AWS S3, Cloudflare R2, Backblaze B2, Tigris, MinIO…),
  signed with SigV4 and sent through the guarded HTTP client.

Adapters know nothing about bots or the `files` table; `services/file_service.py` does.
"""

from src.storage.base import FileGone, FileStorage, StorageError
from src.storage.database import DatabaseStorage, Limits
from src.storage.local import LocalStorage
from src.storage.s3 import S3Location, S3Storage

__all__ = [
    "DatabaseStorage",
    "FileGone",
    "FileStorage",
    "Limits",
    "LocalStorage",
    "S3Location",
    "S3Storage",
    "StorageError",
]
