"""The services' errors, said by a tool: nothing was done, and whether another try can help."""

from botdesk_plugin_sdk import NotDone, Retry

from src.core.errors import AppError, TooManyRequests


def not_done(refused: AppError) -> NotDone:
    return NotDone(refused.message, retry=retry_after(refused))


def retry_after(refused: AppError) -> Retry | None:
    if isinstance(refused, TooManyRequests):
        return Retry.later(refused.retry_after_seconds)
    # A 400 is whatever a service refuses, storage that's away included: only its message says what to do.
    return None if refused.status_code == 400 else Retry.for_status(refused.status_code)
