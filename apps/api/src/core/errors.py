"""Errors that services raise. `main.py` turns them into JSON responses: {"detail": message}, with
"code" too when the web acts on which error it is (not only shows it).

Services stay free of HTTP details: they say *what* went wrong; the status code follows.
"""


def kind_of(error: BaseException) -> str:
    """What went wrong, for a log: "OperationalError, SQLITE_BUSY". The database's own code says more than the type.
    Never the error's words: they can hold what somebody wrote, a key or an address."""
    driver = getattr(error, "orig", None) or error  # SQLAlchemy keeps the driver's error there
    code = getattr(driver, "sqlite_errorname", None) or getattr(driver, "sqlstate", None)
    names = [type(error).__name__, str(code or type(driver).__name__)]
    return ", ".join(dict.fromkeys(names))


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class BadRequest(AppError):
    status_code = 400


class Unauthorized(AppError):
    status_code = 401


class Forbidden(AppError):
    status_code = 403


class NotFound(AppError):
    status_code = 404


class Conflict(AppError):
    status_code = 409


class PayloadTooLarge(AppError):
    status_code = 413


class Unprocessable(AppError):
    """Well formed, but nothing this caller may send now."""

    status_code = 422


class Unavailable(AppError):
    """Something the API depends on (e.g. the memory store) isn't answering. Try again later."""

    status_code = 503


class DatabaseUnavailable(Unavailable):
    """No connection to the database can be made (`core.breaker`). The web shows its own notice for the code.
    `changes`: the request was to change something, and nobody knows whether that was saved before."""

    def __init__(self, *, changes: bool) -> None:
        message = (
            "BotDesk's database stopped answering. Check whether this was saved before you try again."
            if changes
            else "BotDesk's database isn't answering. Try again in a moment."
        )
        super().__init__(message, code="database_unavailable")


class TooManyRequests(AppError):
    """A rate limit (core/rate_limit.py). The response carries Retry-After."""

    status_code = 429

    def __init__(self, message: str, *, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
