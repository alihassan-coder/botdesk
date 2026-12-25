"""Office files made on our own server, with no code from a bot and no other company (ADR 0053): what a bot wrote
as plain arguments becomes a workbook, a document, slides or a PDF. Pure functions: words and rows in, bytes out.

- `markdown`: Markdown as a list of simple blocks, for documents and PDFs alike
- `cells`, `formulas`: what a table's cells mean, and what its formulas come to
- `xlsx`, `docx`, `pptx`, `pdf`: one writer for each kind of file
- `look`: the colours and fonts they share

A file is the same bytes for the same words on the same day, so a call that runs again after a crash finds its own
file (`file_undo`). They can use a whole core for a second or two: call them in a thread.
"""

import io
import zipfile
from datetime import UTC, datetime

from botdesk_plugin_sdk import NotDone, Retry

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
PDF = "application/pdf"
# By the ending of the file's name. The operating system isn't asked: some know no Office types.
KINDS = {".xlsx": XLSX, ".docx": DOCX, ".pptx": PPTX, ".pdf": PDF}


class CantMake(NotDone):
    """A message for the bot: no file was made, and what to change in the call."""

    def __init__(self, message: str, *arguments: str) -> None:
        super().__init__(message, retry=Retry.other_arguments(*arguments))


def made_today() -> datetime:
    """When a file says it was made: the day, so making it again gives the same bytes."""
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def settled(data: bytes) -> bytes:
    """The same Office file (a zip) without the moment each part was packed."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as packed, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as again:
        for part in packed.infolist():
            info = zipfile.ZipInfo(part.filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
            again.writestr(info, packed.read(part))
    return out.getvalue()
