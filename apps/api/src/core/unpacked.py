"""Answers other servers send packed (gzip), opened a little at a time.

A few hundred bytes of gzip can unpack to gigabytes, and httpx unpacks each piece it receives whole, so
a limit on what comes out of httpx is checked too late. Here at most `AT_ONCE` bytes come out at a time:
the reader counts them and stops at its own limit.
"""

import zlib
from collections.abc import AsyncIterable, AsyncIterator

AT_ONCE = 64 * 1024

GZIP = "gzip"
_STARTS = b"\x1f\x8b"  # every gzip body does
# Names that say a body is packed (IANA's list of content codings). Anything else in the header, like
# `utf-8` or `none`, is a mistake, and the body is plain.
_PACKED = {"aes128gcm", "br", "compress", "dcb", "dcz", "deflate", "exi", "gzip", "pack200-gzip", "zstd"}


class Damaged(Exception):
    """What came broke on the way."""


def packed_as(content_encoding: str) -> str:
    """How a body is packed, from its `Content-Encoding`: "" (plain), `GZIP`, or a name `unzipped` can't open."""
    names = [name.strip().lower().removeprefix("x-") for name in content_encoding.split(",")]
    return ", ".join(name for name in names if name in _PACKED)


async def unzipped(raw: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
    """The body of an answer that says it's gzip. Some only say so: that body comes as it is."""
    unpack = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)  # gzip
    start: bytes | None = b""  # what came, until there's enough to see what it is
    plain = False
    try:
        async for chunk in raw:
            if start is not None:
                chunk = start + chunk
                if len(chunk) < len(_STARTS):
                    start = chunk
                    continue
                start, plain = None, not chunk.startswith(_STARTS)
            if plain:
                yield chunk
                continue
            piece = unpack.decompress(chunk, AT_ONCE)
            while piece:
                yield piece
                piece = unpack.decompress(unpack.unconsumed_tail, AT_ONCE)
            if unpack.eof:  # what comes after isn't part of it
                return
    except zlib.error:
        raise Damaged("The answer came damaged.") from None
    if start:
        yield start
