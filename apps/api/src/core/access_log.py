"""Keeps secrets in URLs out of the logs: uvicorn's access log, and the HTTP client's.

A provider sends the browser back to `/api/v1/oauth/callback?code=…&state=…`: the code can be
exchanged for a token (with the verifier) and the state names a sign-in in progress. uvicorn's
access log would print both, so its lines for these paths show `?<redacted>` instead of the query.
A webhook's URL (ADR 0027) is its secret: `/api/v1/hooks/<secret>` shows as `/api/v1/hooks/<redacted>`.
`create_app` installs this, so `pnpm dev`, `start` and any other server get it.
"""

import logging

# Paths whose query string never reaches a log line.
REDACTED_QUERY_PATHS = ("/api/v1/oauth/callback",)
# Paths whose last part is a secret.
SECRET_PATH_PREFIXES = ("/api/v1/hooks/",)
ACCESS_LOGGER = "uvicorn.access"


class RedactOAuthCallback(logging.Filter):
    """uvicorn logs each request as `'%s - "%s %s HTTP/%s" %d'` with (client, method, path with
    query, http version, status). This rewrites the path; every other line passes unchanged."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path, has_query, _ = args[2].partition("?")
            if has_query and path in REDACTED_QUERY_PATHS:
                record.args = (*args[:2], f"{path}?<redacted>", *args[3:])
            elif prefix := next((p for p in SECRET_PATH_PREFIXES if path.startswith(p)), None):
                record.args = (*args[:2], f"{prefix}<redacted>", *args[3:])
        return True


def quiet_http_clients() -> None:
    """httpx logs each request it makes with its whole address at INFO. Some addresses are secrets: a phone's
    push address (ADR 0048) lets anyone who has it send there."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def redact_access_log() -> None:
    """Add the filter to uvicorn's access logger, once."""
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(existing, RedactOAuthCallback) for existing in logger.filters):
        logger.addFilter(RedactOAuthCallback())
