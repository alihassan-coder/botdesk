"""Opening an Office file somebody else made: a zip of XML, and neither can be trusted. A few kilobytes can unpack
to gigabytes, claim a million parts, or name an entity that grows by itself.

So every part is read in small pieces against one budget of bytes and seconds for the whole file, the zip's list is
measured before it's opened, and XML that declares a document type (no Office program writes one) is refused.
Nothing is ever fetched, and no part is kept whole. Whoever reads the events keeps no more of them than it needs
either: a reader that holds "everything until the end of this element" holds whatever a stranger put there."""

import io
import posixpath
import struct
import time
import zipfile
import zlib
from collections.abc import Iterator
from typing import Literal
from xml.parsers import expat

MAX_UNPACKED = 60_000_000  # bytes, all parts read together: far more than the longest text we give back
MAX_PART = 40_000_000  # of one of them
READ_SECONDS = 20.0
_MAX_LIST = 2_000_000  # bytes of the zip's own list: about 20,000 parts
_PIECE = 32 * 1024
_DEEPEST = 1_000  # elements inside each other; the parser keeps every one that's open
_LONGEST_TAG = 1_000_000  # bytes: it keeps an element's own part, with all its attributes, until it ends
_MOST_RELATED = 10_000  # parts that one part points at
_END, _END_64 = b"PK\x05\x06", b"PK\x06\x07"
_PACKED_AS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)  # the others can't be unpacked piece by piece

Event = tuple[Literal["start", "end", "text"], str, dict[str, str]]


class Damaged(ValueError):
    """It isn't an Office file, or not a whole one."""


class TooBig(ValueError):
    """It goes on for longer than anybody's file does. What was read until now is good."""


class Unpacked:
    """Raises `Damaged` when it isn't a zip that can be read safely."""

    def __init__(self, data: bytes) -> None:
        self.ends = time.monotonic() + READ_SECONDS
        self._left = MAX_UNPACKED
        _measure(data)
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError, OSError, struct.error, NotImplementedError) as error:
            raise Damaged(str(error)) from None
        self._parts = {info.filename.lstrip("/").lower(): info for info in self._zip.infolist()}

    def has(self, part: str) -> bool:
        return part.lstrip("/").lower() in self._parts

    def events(self, part: str) -> Iterator[Event]:
        """The part's elements and words as they come, by their plain names (`w:p` is `p`). None when it isn't
        there. Raises `Damaged` or `TooBig`, also in the middle."""
        if (info := self._parts.get(part.lstrip("/").lower())) is None:
            return
        if info.flag_bits & 1 or info.compress_type not in _PACKED_AS:
            raise Damaged("a part is packed in a way no Office program uses")
        found: list[Event] = []
        parser = _parser(found)
        read = 0
        try:
            with self._zip.open(info) as stream:
                while piece := stream.read(_PIECE):
                    self._spend(len(piece))
                    read += len(piece)
                    parser.Parse(piece, False)
                    yield from found
                    found.clear()
                    if read - parser.CurrentByteIndex > _LONGEST_TAG:
                        raise Damaged("an element is far too long")
                    if read > MAX_PART:
                        raise TooBig
                parser.Parse(b"", True)
                yield from found
        except (
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            OSError,
            expat.ExpatError,
            struct.error,
            UnicodeError,
        ) as error:
            raise Damaged(str(error)) from None

    def _spend(self, size: int) -> None:
        self._left -= size
        if self._left < 0:
            raise TooBig
        self.check_time()

    def check_time(self) -> None:
        if time.monotonic() > self.ends:
            raise TooBig

    def related(self, part: str) -> dict[str, tuple[str, str]]:
        """What this part points at: {its id: (the kind's last word, the other part)}."""
        folder, name = posixpath.split(part)
        found: dict[str, tuple[str, str]] = {}
        for event, tag, about in self.events(f"{folder}/_rels/{name}.rels"):
            if len(found) >= _MOST_RELATED:
                break
            if event == "start" and tag == "Relationship" and about.get("TargetMode") != "External":
                target = about.get("Target", "")
                path = (
                    target.lstrip("/")
                    if target.startswith("/")
                    else posixpath.normpath(f"{folder}/{target}").lstrip("/")
                )
                found[about.get("Id", "")] = (about.get("Type", "").rpartition("/")[2], path)
        return found


def _measure(data: bytes) -> None:
    """The zip's list, before anything reads it whole."""
    start = max(0, len(data) - 65_557)
    at = data.rfind(_END, start)
    if at < 0 or len(data) - at < 22:
        raise Damaged("there's no list of parts")
    (size,) = struct.unpack_from("<L", data, at + 12)
    if size > _MAX_LIST or data[max(0, at - 20) : at].startswith(_END_64):
        raise Damaged("its list of parts is far too long")


def _parser(found: list[Event]) -> expat.XMLParserType:
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    skipped = 0  # inside what stands there for older programs, a second time
    deep = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal skipped, deep
        deep += 1
        if deep > _DEEPEST:
            raise Damaged("its elements stand far too deep inside each other")
        tag = name.rpartition(" ")[2]
        if skipped or tag == "Fallback":
            skipped += 1
            return
        found.append(("start", tag, {key.rpartition(" ")[2]: value for key, value in attributes.items()}))

    def end(name: str) -> None:
        nonlocal skipped, deep
        deep -= 1
        if skipped:
            skipped -= 1
            return
        found.append(("end", name.rpartition(" ")[2], {}))

    def words(text: str) -> None:
        if not skipped:
            found.append(("text", text, {}))

    def refuse(*_: object) -> None:
        raise Damaged("it declares a document type")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = words
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    return parser
