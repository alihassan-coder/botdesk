"""Requests that aren't a GET and still keep nothing anybody would miss: signing in, a test, what you have read.
When the database stops answering in the middle of one, "try again" is the whole answer. After any other change it
may have been saved already, so the person is told to look first (`core.errors.DatabaseUnavailable`)."""

from collections.abc import Callable
from typing import Any

from starlette.requests import Request

from src.api.middleware import UNSAFE_METHODS

_THEY_DO: set[Callable[..., Any]] = set()


def keeps_nothing[Endpoint: Callable[..., Any]](endpoint: Endpoint) -> Endpoint:
    """For a route: `@router.post(…)` above it, `async def` below."""
    _THEY_DO.add(endpoint)
    return endpoint


def may_have_saved(request: Request) -> bool:
    return request.method in UNSAFE_METHODS and request.scope.get("endpoint") not in _THEY_DO
