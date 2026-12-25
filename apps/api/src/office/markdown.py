"""Markdown as a list of simple blocks: what `docx`, `pdf` and `pptx` draw, each in its own way.

markdown-it reads it (CommonMark, with tables and strikethrough). HTML is never kept as HTML: a `<br>` breaks the
line, any other tag goes and its words stay. What only looks like a tag, as in "Dear <name>", stays as it's written."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from markdown_it import MarkdownIt
from markdown_it.token import Token

from src.office import writable
from src.office.cells import cell_of

_READER = MarkdownIt("commonmark").enable(["table", "strikethrough"])
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9]*+)[^<>]*+>|<![A-Za-z][^<>]*+>")  # each letter is read once
_HTML = frozenset(
    """
    a abbr article aside b big blockquote body button center cite code col colgroup dd del details div dl dt em
    figcaption figure font footer form h1 h2 h3 h4 h5 h6 head header hr html i iframe img input ins kbd label li
    link main mark meta nav ol p pre q s samp script section small span strike strong style sub summary sup svg
    table tbody td tfoot th thead title tr tt u ul var video wbr br
    """.split()  # noqa: SIM905 - easier to read
)
_LINKS = ("https://", "http://", "mailto:")
MAX_DEPTH = 4  # of lists inside lists; deeper ones are drawn at this depth


@dataclass(frozen=True)
class Words:
    """Words that look the same."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strike: bool = False
    link: str = ""


Line = tuple[Words, ...]


@dataclass(frozen=True)
class Heading:
    level: int  # 1 is the title
    words: Line


@dataclass(frozen=True)
class Paragraph:
    words: Line
    depth: int = 0  # inside a list


@dataclass(frozen=True)
class Item:
    words: Line
    depth: int = 0
    number: int | None = None  # None: a bullet
    first: bool = False  # it starts a list


@dataclass(frozen=True)
class Quote:
    words: Line


@dataclass(frozen=True)
class Code:
    text: str


@dataclass(frozen=True)
class Table:
    rows: tuple[tuple[Line, ...], ...]  # the first is its headings
    align: tuple[str, ...] = ()  # left | center | right, for each column


@dataclass(frozen=True)
class Picture:
    source: str
    caption: str = ""


@dataclass(frozen=True)
class Rule:
    pass


Block = Heading | Paragraph | Item | Quote | Code | Table | Picture | Rule


def plain(words: Sequence[Words]) -> str:
    return "".join(part.text for part in words)


def blocks_of(text: str) -> list[Block]:
    reading = _Reading()
    for token in _READER.parse(writable(text.replace("\r\n", "\n"))):
        reading.take(token)
    return reading.blocks


@dataclass
class _List:
    number: int | None  # the next item's
    started: bool = False


@dataclass
class _Reading:
    blocks: list[Block] = field(default_factory=list)
    lists: list[_List] = field(default_factory=list)
    item: bool = False  # the next words are an item's own
    quotes: int = 0
    level: int = 0  # of the heading being read
    rows: list[tuple[Line, ...]] | None = None
    row: list[Line] = field(default_factory=list)
    align: list[str] = field(default_factory=list)

    def take(self, token: Token) -> None:
        match token.type:
            case "heading_open":
                self.level = int(token.tag[1:])
            case "heading_close":
                self.level = 0
            case "bullet_list_open":
                self.lists.append(_List(None))
            case "ordered_list_open":
                self.lists.append(_List(int(token.attrGet("start") or 1)))
            case "bullet_list_close" | "ordered_list_close":
                self.lists.pop()
            case "list_item_open":
                self.item = True
            case "blockquote_open":
                self.quotes += 1
            case "blockquote_close":
                self.quotes -= 1
            case "table_open":
                self.rows, self.align = [], []
            case "tr_open":
                self.row = []
            case "th_open":
                self.align.append(_side(str(token.attrGet("style") or "")))
            case "tr_close":
                if self.rows is not None:
                    self.rows.append(tuple(self.row))
            case "table_close":
                self.blocks.append(Table(tuple(self.rows or ()), tuple(self.align)))
                self.rows = None
            case "fence" | "code_block":
                self.blocks.append(Code(token.content.rstrip("\n")))
            case "html_block":
                if words := _without_tags(_BREAK.sub("\n", token.content)).strip():
                    self.blocks.append(Paragraph((Words(words),)))
            case "hr":
                self.blocks.append(Rule())
            case "inline":
                self._words(token)

    def _words(self, token: Token) -> None:
        words, pictures = _inline(token.children or [])
        if self.rows is not None:
            self.row.append(words)
            return
        if words:
            self.blocks.append(self._block(words))
        self.blocks += pictures

    def _block(self, words: Line) -> Block:
        if self.level:
            return Heading(self.level, words)
        if self.lists:
            depth = min(len(self.lists), MAX_DEPTH) - 1
            if not self.item:
                return Paragraph(words, depth=depth + 1)
            self.item, here = False, self.lists[-1]
            made = Item(words, depth, here.number, first=not here.started)
            here.started = True
            if here.number is not None:
                here.number += 1
            return made
        return Quote(words) if self.quotes else Paragraph(words)


def _without_tags(html: str) -> str:
    begins, *others = html.split("<!--")
    html = begins + "".join(each.partition("-->")[2] if "-->" in each else f"<!--{each}" for each in others)
    return _TAG.sub(lambda tag: tag[0] if tag[1] and tag[1].lower() not in _HTML else "", html)


def _side(style: str) -> str:
    return next((side for side in ("right", "center") if side in style), "left")


def _inline(tokens: Sequence[Token]) -> tuple[Line, list[Block]]:
    """The words of one line, and the pictures in it (they stand on their own, below it)."""
    words: list[Words] = []
    pictures: list[Block] = []
    now = Words("")
    for token in tokens:
        match token.type:
            case "text":
                words.append(replace(now, text=writable(token.content)))  # it may have been written as &#12;
            case "code_inline":
                words.append(replace(now, text=token.content, code=True))
            case "softbreak":
                words.append(replace(now, text=" "))
            case "hardbreak":
                words.append(replace(now, text="\n"))
            case "html_inline":
                if _BREAK.fullmatch(token.content):
                    words.append(replace(now, text="\n"))
                elif kept := _without_tags(token.content):
                    words.append(replace(now, text=kept))
            case "strong_open" | "strong_close":
                now = replace(now, bold=token.nesting > 0)
            case "em_open" | "em_close":
                now = replace(now, italic=token.nesting > 0)
            case "s_open" | "s_close":
                now = replace(now, strike=token.nesting > 0)
            case "link_open":
                address = str(token.attrGet("href") or "")
                now = replace(now, link=address if address.startswith(_LINKS) else "")
            case "link_close":
                now = replace(now, link="")
            case "image":
                pictures.append(Picture(str(token.attrGet("src") or ""), token.content.strip()))
    return _joined(words), pictures


def _joined(words: Sequence[Words]) -> Line:
    """Neighbours that look the same as one, without spaces at the ends."""
    joined: list[Words] = []
    for part in words:
        if joined and replace(joined[-1], text="") == replace(part, text=""):
            joined[-1] = replace(joined[-1], text=joined[-1].text + part.text)
        elif part.text:
            joined.append(part)
    if joined:
        joined[0] = replace(joined[0], text=joined[0].text.lstrip())
        joined[-1] = replace(joined[-1], text=joined[-1].text.rstrip())
    return tuple(part for part in joined if part.text)


def column_sides(table: Table) -> list[str]:
    """Where each column's words stand: as the table says, and numbers to the right when it doesn't."""
    width = max(map(len, table.rows), default=0)
    sides = [*table.align, *["left"] * width][:width]
    for at, side in enumerate(sides):
        cells = [cell_of(plain(row[at])) for row in table.rows[1:] if at < len(row) and row[at]]
        if side == "left" and cells and all(cell.kind == "number" for cell in cells):
            sides[at] = "right"
    return sides


def line_of(text: str) -> Line:
    """One line's words, with what's **bold** in them; whatever else it looks like, it's a line."""
    blocks = blocks_of(text)
    if len(blocks) == 1 and isinstance(blocks[0], Paragraph):
        return blocks[0].words
    return (Words(text.strip()),) if text.strip() else ()
