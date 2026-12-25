"""Reading a request's raw body, for the routes that take one instead of JSON or a form."""

from fastapi import Request

from src.core.errors import PayloadTooLarge


async def read_body(request: Request, max_bytes: int, too_big: str) -> bytes:
    """The body, refused with 413 as soon as it says (or turns out) to be over `max_bytes`: never held whole first."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise PayloadTooLarge(too_big)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > max_bytes:
            raise PayloadTooLarge(too_big)
    return bytes(body)
