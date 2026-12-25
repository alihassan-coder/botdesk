"""Packed answers of other servers, opened a little at a time (`core/unpacked.py`)."""

import gzip
from collections.abc import AsyncIterator

import pytest

from src.core.unpacked import AT_ONCE, GZIP, Damaged, packed_as, unzipped

TEXT = b"Orders for Thursday. " * 20_000


async def _opened(body: bytes, at_once: int) -> list[bytes]:
    async def sent() -> AsyncIterator[bytes]:
        for i in range(0, len(body), at_once):
            yield body[i : i + at_once]

    return [piece async for piece in unzipped(sent())]


@pytest.mark.parametrize("at_once", [1, 2, 7, 1_000_000])
async def test_it_opens_however_the_answer_arrives(at_once: int) -> None:
    pieces = await _opened(gzip.compress(TEXT), at_once)
    assert b"".join(pieces) == TEXT and max(map(len, pieces)) <= AT_ONCE


@pytest.mark.parametrize("body", [b"", b"{", b"\x1f", b'{"ok": true}'])
async def test_a_body_that_only_says_its_packed_comes_as_it_is(body: bytes) -> None:
    for at_once in (1, 100):
        assert b"".join(await _opened(body, at_once)) == body


async def test_a_broken_one_says_so() -> None:
    with pytest.raises(Damaged):
        await _opened(gzip.compress(TEXT)[:20] + b"broken" * 10, 5)


def test_what_the_header_says() -> None:
    assert {packed_as(name) for name in ("gzip", "GZIP", "x-gzip", "identity, gzip")} == {GZIP}
    assert {packed_as(name) for name in ("", "identity", "utf-8", "none")} == {""}
    assert packed_as("gzip, gzip") == "gzip, gzip" and packed_as("br") == "br"
