"""The jobs behind a messaging app, as others queue them (ADR 0063). Their work is in `outbox` and `inbox`."""

import uuid
from dataclasses import replace
from datetime import datetime

from src.jobs.queue import Job

SEND_TO_CHANNEL = "send_to_channel"
READ_CHANNEL_FILES = "read_channel_files"


def send_job(chat_id: uuid.UUID, conversation: str, *, again: uuid.UUID | None = None) -> Job:
    """Brings one linked chat up to date over there, one job at a time for each conversation. `again`: also look at
    this approval's card, whatever happened since."""
    key = f"channel chat:{chat_id}" + (f":{again}" if again else "")
    args = {"chat_id": str(chat_id), "conversation": conversation, "again": str(again) if again else None}
    return Job(SEND_TO_CHANNEL, {**args}, lock=f"channel:{conversation}", queueing_lock=key)


def later_job(chat_id: uuid.UUID, conversation: str, run_at: datetime) -> Job:
    """Waiting for its time it holds no lock, or it would hold up everything behind it: it joins the line when it's
    due."""
    job = send_job(chat_id, conversation)
    args = {**job.args, "joins_line": True}
    return replace(job, args=args, lock=None, queueing_lock=f"channel later:{chat_id}", run_at=run_at)


def read_files_job(update_id: uuid.UUID, attempt: int = 0, run_at: datetime | None = None) -> Job:
    """Fetches the files that came with a message, then puts all of it into the chat."""
    key = f"channel files:{update_id}:{attempt}"
    return Job(READ_CHANNEL_FILES, {"update_id": str(update_id), "attempt": attempt}, queueing_lock=key, run_at=run_at)
