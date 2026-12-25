"""PDFs from the same Markdown as documents: headings with bookmarks, lists, tables, pictures, page numbers.

A PDF brings its letters along, so it can only hold those of a font we have. Helvetica, which every reader has, does
for Western European text; for the rest of Latin and for Cyrillic there's Geist (OFL, `fonts/`). Arabic, Urdu,
Hebrew, Chinese, Hindi and the like need fonts and shaping of their own: rather than a page of empty boxes, the bot
is told to make a Word document, where they come out right."""

import io
import unicodedata
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.fonts import addMapping
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfgen.textobject import PDFTextObject
from reportlab.platypus import Flowable, HRFlowable, Image, Paragraph, SimpleDocTemplate
from reportlab.platypus import Table as Grid
from reportlab.platypus.doctemplate import LayoutError

from src.office import CantMake
from src.office.look import INK, LINK, QUIET, RULE, SHADE, SOFT
from src.office.markdown import (
    Block,
    Code,
    Heading,
    Item,
    Line,
    Picture,
    Quote,
    Rule,
    Table,
    column_sides,
    plain,
)
from src.office.markdown import Paragraph as Words
from src.office.pictures import Ready

_FONT = Path(__file__).parent / "fonts" / "Geist-Regular.ttf"
_OURS, _OURS_BOLD, _EVERYONES = "BotDeskGeist", "BotDeskGeist-Bold", "Helvetica"
_MARGIN, _ABOVE = 2.3 * cm, 2 * cm
_FREE = 12  # a frame keeps 6 free on each side
_MOST_UPRIGHT, _MOST_COLUMNS = 10, 24  # more columns turn the pages; more than those are too narrow for a word
_HEADINGS = {1: (22, 0, 12), 2: (15, 16, 6), 3: (12.5, 12, 4), 4: (11, 10, 3), 5: (11, 8, 3), 6: (11, 8, 3)}
_LONGEST_CELL = 1_500  # letters: a row can't be taller than a page
# Signs without letters of their own in either font, in letters that say the same.
_INSTEAD = {
    **dict.fromkeys("✓✔✅☑", "[x]"),
    **dict.fromkeys("☐⬜□", "[ ]"),
    **dict.fromkeys("✗✘❌☒", "[-]"),
    **dict.fromkeys("★☆⭐", "*"),
    **dict.fromkeys("■▪◆●▶►", "•"),
    **dict.fromkeys("\u2010\u2011\u2212", "-"),
    **{"₨": "Rs", "₺": "TL", "₦": "NGN", "\u202f": "\u00a0", "\u2009": " ", "\ufeff": "", "\u200b": ""},
}
_SCRIPTS = {"CJK": "Chinese", "HIRAGANA": "Japanese", "KATAKANA": "Japanese", "HANGUL": "Korean", "DEVANAGARI": "Hindi"}


def make(blocks: Sequence[Block], pictures: Mapping[str, Ready], *, title: str) -> tuple[bytes, list[str]]:
    """The PDF, and what the bot should know about it. Raises `CantMake` for letters no font here has."""
    words = title + "".join(_words_in(block) for block in blocks)
    letters = _Letters(words)
    out = io.BytesIO()
    columns = max((_columns(block) for block in blocks if isinstance(block, Table)), default=0)
    if columns > _MOST_COLUMNS:
        raise CantMake(
            f"A table of {columns} columns doesn't fit on a page: {_MOST_COLUMNS} do. Make it a workbook (.xlsx), or "
            "leave some of them out.",
            "path",
            "text",
        )
    size = landscape(A4) if columns > _MOST_UPRIGHT else A4
    page = SimpleDocTemplate(
        out,
        pagesize=size,
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=_ABOVE,
        bottomMargin=_ABOVE,
        title=letters.fitting(title)[:250],
        author="",
        invariant=1,  # the same bytes for the same words
    )
    drawing = _Drawing(letters, pictures, size[0] - 2 * _MARGIN - _FREE, size[1] - 2 * _ABOVE - _FREE)
    for block in blocks:
        drawing.add(block)
    numbered = _numbered(letters)
    try:
        page.build(drawing.story, onFirstPage=numbered, onLaterPages=numbered, canvasmaker=_Canvas)
    except LayoutError:
        raise CantMake(
            "Something in it is too tall for a page, most likely the headings of a table. Make them shorter, or make "
            "it a Word document (.docx).",
            "text",
            "path",
        ) from None
    lost = "".join(sorted(letters.lost))
    return out.getvalue(), [f"Left out, because no PDF font here has them: {lost[:60]}"] if lost else []


def _columns(table: Table) -> int:
    return max(map(len, table.rows), default=0)


def _words_in(block: Block) -> str:
    match block:
        case Table(rows):
            return "".join(plain(cell) for row in rows for cell in row)
        case Code(text):
            return text
        case Picture(_, caption):
            return caption
        case Rule():
            return ""
        case Heading() | Words() | Item() | Quote():
            return plain(block.words)
    return ""


# Letters


@lru_cache
def _drawn() -> frozenset[int]:
    """The signs our own font has; it's read once, and drawn heavier for bold."""
    regular = TTFont(_OURS, str(_FONT))
    pdfmetrics.registerFont(regular)
    pdfmetrics.registerFont(TTFont(_OURS_BOLD, str(_FONT)))
    for italic in (0, 1):
        addMapping(_OURS, 0, italic, _OURS)
        addMapping(_OURS, 1, italic, _OURS_BOLD)
    return frozenset(regular.face.charToGlyph)


class _Letters:
    """The font for this text, and the text as it can draw it."""

    def __init__(self, text: str) -> None:
        self.lost: set[str] = set()
        self._own = not _western(self._instead(text))
        self._has = _drawn() if self._own else frozenset()
        if self._own:
            self._refuse_what_needs_another_font(text)
        self.font = _OURS if self._own else _EVERYONES
        self.bold = _OURS_BOLD if self._own else "Helvetica-Bold"
        self.mono = _OURS if self._own else "Courier"

    @staticmethod
    def _instead(text: str) -> str:
        return "".join(_INSTEAD.get(char, char) for char in unicodedata.normalize("NFC", text))

    def _refuse_what_needs_another_font(self, text: str) -> None:
        missing: dict[str, int] = {}
        for char in self._instead(text):
            if ord(char) not in self._has and unicodedata.category(char)[0] == "L":
                name = unicodedata.name(char, "OTHER").split()[0]
                script = _SCRIPTS.get(name, name.capitalize())
                missing[script] = missing.get(script, 0) + 1
        if missing:
            script = max(missing, key=lambda each: missing[each])
            raise CantMake(
                f"{script} letters can't be drawn in a PDF here. Make it a Word document: the same call with a path "
                "that ends in .docx. People can save that as a PDF themselves.",
                "path",
            )

    def fitting(self, text: str) -> str:
        found = []
        for char in self._instead(text):
            if char in "\n\t" or (ord(char) in self._has if self._own else _western(char)):
                found.append(char)
            elif unicodedata.category(char) not in ("Cf", "Mn", "Cc"):
                self.lost.add(char)
        return "".join(found)

    def markup(self, words: Line, *, bold: bool = False) -> str:
        """The words as reportlab reads them."""
        parts = []
        for part in words:
            text = escape(self.fitting(part.text)).replace("\n", "<br/>")
            if part.code:
                text = f'<font face="{self.mono}">{text}</font>'
            if part.bold or bold:
                text = f"<b>{text}</b>"
            if part.italic:
                text = f"<i>{text}</i>"
            if part.strike:
                text = f"<strike>{text}</strike>"
            if part.link:
                text = f'<a href={quoteattr(part.link)} color="#{LINK}"><u>{text}</u></a>'
            parts.append(text)
        return "".join(parts)


def _western(text: str) -> bool:
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


class _Text(PDFTextObject):  # type: ignore[misc]  # reportlab has no types
    """Draws our own font's bold: the same letters with an outline in their own colour."""

    def setFont(self, name: str, size: float, leading: float | None = None) -> None:
        super().setFont(name, size, leading)
        self._weigh(name, size)

    def _setFont(self, name: str, size: float) -> None:
        super()._setFont(name, size)
        self._weigh(name, size)

    def _weigh(self, name: str, size: float) -> None:
        heavy = name == _OURS_BOLD
        self.setTextRenderMode(2 if heavy else 0)
        if heavy:
            self.setStrokeColor(getattr(self, "_fillColorObj", self._canvas._fillColorObj))
            self._code.append(f"{size * 0.03:.3f} w")

    def setFillColor(self, *args: Any, **kwargs: Any) -> None:
        super().setFillColor(*args, **kwargs)
        self.setStrokeColor(self._fillColorObj)


class _Canvas(Canvas):  # type: ignore[misc]
    def beginText(self, x: float = 0, y: float = 0, direction: Any = None) -> PDFTextObject:
        return _Text(self, x, y, direction=direction)


def _numbered(letters: _Letters) -> Any:
    def draw(canvas: Canvas, page: SimpleDocTemplate) -> None:
        if page.page == 1 and not getattr(canvas, "_goes_on", False):
            canvas._goes_on = True
            return  # a letter of one page needs no number
        canvas.saveState()
        canvas.setFont(letters.font, 9)
        canvas.setFillColor(HexColor(f"#{SOFT}"))
        canvas.drawCentredString(page.pagesize[0] / 2, 1.1 * cm, str(page.page))
        canvas.restoreState()

    return draw


# Drawing


class _Marked(Flowable):  # type: ignore[misc]
    """A heading's place in the list of contents that readers show at the side."""

    def __init__(self, words: str, level: int, key: str) -> None:
        super().__init__()
        self._words, self._level, self._key = words, level, key
        self.width = self.height = 0
        self.keepWithNext = 1

    def draw(self) -> None:
        self.canv.bookmarkHorizontal(self._key, 0, 24)
        self.canv.addOutlineEntry(self._words, self._key, self._level, closed=False)


class _Beside(Flowable):  # type: ignore[misc]
    """A paragraph with a line down its left side: a quote."""

    def __init__(self, inside: Paragraph) -> None:
        super().__init__()
        self._inside = inside
        self.spaceAfter = 10

    def wrap(self, width: float, height: float) -> tuple[float, float]:
        _, self._height = self._inside.wrap(width, height)
        return width, self._height

    def split(self, width: float, height: float) -> list[Flowable]:
        return [_Beside(part) for part in self._inside.split(width, height)]

    def draw(self) -> None:
        self.canv.setStrokeColor(HexColor(f"#{RULE}"))
        self.canv.setLineWidth(2)
        self.canv.line(4, 0, 4, self._height)
        self._inside.drawOn(self.canv, 0, 0)


class _Drawing:
    def __init__(self, letters: _Letters, pictures: Mapping[str, Ready], width: float, height: float) -> None:
        self.story: list[Flowable] = []
        self._width, self._height = width, height  # what there is on a page
        self._letters, self._pictures = letters, pictures
        self._base = ParagraphStyle(
            "words",
            fontName=letters.font,
            fontSize=10.5,
            leading=15.5,
            textColor=HexColor(f"#{INK}"),
            spaceBefore=6,
            spaceAfter=8,
        )
        self._level = -1  # of the last heading's bookmark

    def _style(self, **changes: Any) -> ParagraphStyle:
        return ParagraphStyle("more", parent=self._base, **changes)

    def add(self, block: Block) -> None:
        match block:
            case Heading(level, words):
                self._heading(level, words)
            case Words(words, depth):
                self._paragraph(words, self._style(leftIndent=18 * depth) if depth else self._base)
            case Item(words, depth, number):
                mark = "•" if number is None else f"{number}."
                style = self._style(
                    leftIndent=18 * (depth + 1), bulletIndent=18 * depth + 4, spaceBefore=0, spaceAfter=3
                )
                self.story.append(Paragraph(self._letters.markup(words) or " ", style, bulletText=mark))
            case Quote(words):
                style = self._style(leftIndent=16, textColor=HexColor(f"#{QUIET}"))
                self.story.append(_Beside(Paragraph(self._letters.markup(words), style)))
            case Code(text):
                self._code(text)
            case Rule():
                self.story.append(HRFlowable("100%", 0.7, color=HexColor(f"#{RULE}"), spaceBefore=6, spaceAfter=12))
            case Table():
                self._table(block)
            case Picture(source, caption):
                self._picture(self._pictures.get(source), caption)

    def _paragraph(self, words: Line, style: ParagraphStyle, *, bold: bool = False) -> None:
        if markup := self._letters.markup(words, bold=bold):
            self.story.append(Paragraph(markup, style))

    def _heading(self, level: int, words: Line) -> None:
        size, before, after = _HEADINGS[level]
        text = self._letters.fitting(plain(words)).replace("\n", " ")
        if not text.strip():
            return
        self._level = min(level - 1, self._level + 1)  # a list of contents can't skip a level
        self.story.append(_Marked(text[:200], self._level, f"heading-{len(self.story)}"))
        style = self._style(fontSize=size, leading=size * 1.25, spaceBefore=before, spaceAfter=after, keepWithNext=1)
        self._paragraph(words, style, bold=True)

    def _code(self, text: str) -> None:
        lines = [escape(self._letters.fitting(line)).replace(" ", "\u00a0") for line in text.expandtabs(4).split("\n")]
        shade = HexColor(f"#{SHADE}")
        style = self._style(
            fontName=self._letters.mono, fontSize=8.5, leading=12, backColor=shade, borderPadding=6, spaceBefore=8
        )
        style.spaceAfter = 14
        self.story.append(Paragraph("<br/>".join(lines), style))

    def _table(self, block: Table) -> None:
        width = _columns(block)
        if not width:
            return
        size = 9.5 if width <= 5 else 8.5 if width <= 8 else 7
        beside = 5 if width <= _MOST_UPRIGHT else 3
        sides = {"right": TA_RIGHT, "center": TA_CENTER}
        styles = [
            self._style(fontSize=size, leading=size * 1.35, spaceBefore=0, spaceAfter=0, alignment=sides.get(side, 0))
            for side in column_sides(block)
        ]
        cells = []
        for at, row in enumerate(block.rows):
            if any(len(plain(cell)) > _LONGEST_CELL for cell in row):
                raise CantMake("A table's cell holds too much text for a page. Put it under the table instead.", "text")
            filled = [row[column] if column < len(row) else () for column in range(width)]
            cells.append(
                [
                    Paragraph(self._letters.markup(cell, bold=at == 0), styles[column])
                    for column, cell in enumerate(filled)
                ]
            )
        rule = HexColor(f"#{RULE}")
        grid = Grid(
            cells, colWidths=_widths(block, width, size, self._width), repeatRows=1, splitInRow=1, hAlign="LEFT"
        )
        grid.setStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), HexColor(f"#{SHADE}")),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, rule),
                ("LINEABOVE", (0, 0), (-1, 0), 0.5, rule),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                *((f"{side}PADDING", (0, 0), (-1, -1), 5) for side in ("TOP", "BOTTOM")),
                *((f"{side}PADDING", (0, 0), (-1, -1), beside) for side in ("LEFT", "RIGHT")),
            ]
        )
        grid.spaceBefore, grid.spaceAfter = 4, 14  # not spacers: at the end they'd make a page of their own
        self.story.append(grid)

    def _picture(self, picture: Ready | None, caption: str) -> None:
        if picture is None:
            return
        tall = min(17 * cm, self._height - 40)  # with its caption
        fits = min(0.75, self._width / picture.width, tall / picture.height)  # of a point: 96 dots an inch
        shown = Image(io.BytesIO(picture.data), picture.width * fits, picture.height * fits)
        shown.spaceBefore, shown.spaceAfter = 6, 4 if caption else 14
        self.story.append(shown)
        if caption:
            style = self._style(
                fontSize=9,
                leading=12,
                alignment=TA_CENTER,
                textColor=HexColor(f"#{SOFT}"),
                spaceBefore=4,
                spaceAfter=12,
            )
            self.story.append(Paragraph(escape(self._letters.fitting(caption)), style))


def _widths(block: Table, width: int, size: float, room: float) -> list[float]:
    """Room for each column by what's in it: its longest word fits, and long texts share what's left."""
    longest, whole = [0.0] * width, [0.0] * width
    for row in block.rows:
        for at, cell in enumerate(row):
            text = plain(cell)
            longest[at] = max(longest[at], max((len(word) for word in text.split()), default=0))
            whole[at] = max(whole[at], min(len(text), 60))
    letter = size * 0.6
    least = [min(words * letter, 150) + 12 for words in longest]
    wanted = [max(low, letters * letter + 12) for low, letters in zip(least, whole, strict=True)]
    if sum(wanted) <= room:
        spare = room - sum(wanted)
        return [each + spare * each / sum(wanted) for each in wanted]
    if sum(least) >= room:
        return [room * each / sum(least) for each in least]
    share = (room - sum(least)) / (sum(wanted) - sum(least))
    return [low + (high - low) * share for low, high in zip(least, wanted, strict=True)]
