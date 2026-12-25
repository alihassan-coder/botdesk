"""Word documents from Markdown: headings Word knows as headings, real lists and tables, links that work."""

import io
from collections.abc import Mapping, Sequence
from typing import Any

from docx import Document
from docx.document import Document as Doc
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt, RGBColor
from docx.table import _Cell
from docx.text.paragraph import Paragraph as Para

from src.office import made_today, settled
from src.office.look import FONT, INK, LINK, MONO, QUIET, RULE, SHADE, SOFT, reads_right_to_left
from src.office.markdown import (
    MAX_DEPTH,
    Block,
    Code,
    Heading,
    Item,
    Line,
    Paragraph,
    Picture,
    Quote,
    Rule,
    Table,
    column_sides,
    plain,
)
from src.office.pictures import Ready

_PAGE_WIDTH, _MARGIN = Cm(21), Cm(2.3)
_TEXT_WIDTH = _PAGE_WIDTH - 2 * _MARGIN
_OTHER_SCRIPTS = "Arial"  # for Arabic, Urdu and Hebrew letters, which Calibri doesn't have
_NUMBERED_FROM = 2_500  # characters: a shorter text is a letter or a note, without page numbers
# (points, space before, space after) of each level of heading.
_HEADINGS = {1: (22, 0, 10), 2: (15, 18, 6), 3: (12.5, 14, 4), 4: (11, 12, 3), 5: (11, 10, 3), 6: (11, 10, 3)}


def make(blocks: Sequence[Block], pictures: Mapping[str, Ready], *, title: str) -> bytes:
    """`pictures`: by the source they have in the text."""
    doc = Document()
    _look(doc, title)
    drawing = _Drawing(doc, pictures)
    for block in blocks:
        drawing.add(block)
    words = sum(len(plain(block.words)) for block in blocks if isinstance(block, (Heading, Paragraph, Item)))
    if words > _NUMBERED_FROM:
        _number_pages(doc)
    out = io.BytesIO()
    doc.save(out)
    return settled(out.getvalue())


def _look(doc: Doc, title: str) -> None:
    about = doc.core_properties
    about.title, about.author, about.comments = title[:250], "", ""
    about.created = about.modified = made_today()
    page = doc.sections[0]
    page.page_width, page.page_height = _PAGE_WIDTH, Cm(29.7)
    page.left_margin = page.right_margin = _MARGIN
    page.top_margin = page.bottom_margin = Cm(2.2)
    normal = doc.styles["Normal"]
    _set_font(normal, 11, INK)
    normal.paragraph_format.space_after, normal.paragraph_format.line_spacing = Pt(8), 1.2
    for level, (size, before, after) in _HEADINGS.items():
        style = doc.styles[f"Heading {level}"]
        _set_font(style, size, INK if level < 5 else SOFT)
        style.font.bold, style.font.italic = True, False
        style.paragraph_format.space_before, style.paragraph_format.space_after = Pt(before), Pt(after)
        style.paragraph_format.line_spacing, style.paragraph_format.keep_with_next = 1.1, True


def _set_font(style: Any, size: float, color: str) -> None:
    style.font.name, style.font.size, style.font.color.rgb = FONT, Pt(size), RGBColor.from_string(color)
    looks = style.element.get_or_add_rPr()
    fonts = looks.find(qn("w:rFonts"))
    for old in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):  # the template's own win otherwise
        fonts.attrib.pop(qn(f"w:{old}"), None)
    fonts.set(qn("w:cs"), _OTHER_SCRIPTS)
    if (other := looks.find(qn("w:szCs"))) is None:
        other = OxmlElement("w:szCs")
        looks.find(qn("w:sz")).addnext(other)
    other.set(qn("w:val"), str(int(size * 2)))


def _number_pages(doc: Doc) -> None:
    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for part in ("begin", "PAGE", "end"):
        run = footer.add_run()
        run.font.size, run.font.color.rgb = Pt(9), RGBColor.from_string(SOFT)
        run._r.append(_element("w:instrText", part) if part == "PAGE" else _element("w:fldChar", fldCharType=part))


class _Drawing:
    def __init__(self, doc: Doc, pictures: Mapping[str, Ready]) -> None:
        self._doc, self._pictures = doc, pictures
        self._numbering = _Numbering(doc)

    def add(self, block: Block) -> None:
        match block:
            case Heading(level, words):
                self._words(self._doc.add_heading(level=level), words)
            case Paragraph(words, depth):
                para = self._doc.add_paragraph()
                if depth:
                    para.paragraph_format.left_indent = Cm(0.74 * depth)
                self._words(para, words)
            case Item():
                para = self._doc.add_paragraph()
                para.paragraph_format.space_after = Pt(3)
                self._numbering.apply(para, block)
                self._words(para, block.words)
            case Quote(words):
                para = self._doc.add_paragraph()
                para.paragraph_format.left_indent = Cm(0.6)
                _border(para, "left", size=18, space=10)
                self._words(para, words, color=QUIET)
            case Code(text):
                self._code(text)
            case Rule():
                _border(self._doc.add_paragraph(), "bottom", size=6, space=1)
            case Table():
                self._table(block)
            case Picture(source, caption):
                self._picture(self._pictures.get(source), caption)

    def _words(self, para: Para, words: Line, *, color: str = "", bold: bool = False) -> None:
        backwards = reads_right_to_left(plain(words))
        if backwards:
            _put(para, OxmlElement("w:bidi"))
        for part in words:
            run = para.add_run(part.text)
            run.bold, run.italic = part.bold or bold or None, part.italic or None
            run.font.strike = part.strike or None
            if part.code:
                run.font.name, run.font.size = MONO, Pt(10)
            if color:
                run.font.color.rgb = RGBColor.from_string(color)
            if backwards:
                run.font.rtl, run.font.cs_bold = True, run.bold
            if part.link:
                self._link(para, run, part.link)

    def _link(self, para: Para, run: Any, address: str) -> None:
        run.font.color.rgb, run.font.underline = RGBColor.from_string(LINK), True
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), para.part.relate_to(address, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        run._r.addprevious(link)
        link.append(run._r)

    def _code(self, text: str) -> None:
        para = self._doc.add_paragraph()
        para.paragraph_format.line_spacing = 1.0
        run = para.add_run(text)
        run.font.name, run.font.size = MONO, Pt(9.5)
        _put(para, _element("w:shd", val="clear", color="auto", fill=SHADE))

    def _table(self, block: Table) -> None:
        width = max(map(len, block.rows), default=0)
        if not width:
            return
        table = self._doc.add_table(len(block.rows), width)
        words = " ".join(plain(cell) for row in block.rows[:3] for cell in row)
        _dress(table._tbl.tblPr, backwards=reads_right_to_left(words))
        sides = column_sides(block)
        for at, (row, given) in enumerate(zip(table.rows, block.rows, strict=True)):
            about = row._tr.get_or_add_trPr()
            about.append(OxmlElement("w:cantSplit"))
            if at == 0:
                about.append(OxmlElement("w:tblHeader"))  # again on every page
            for column, cell in enumerate(row.cells):
                self._cell(cell, given[column] if column < len(given) else (), sides[column], heading=at == 0)
        after = self._doc.add_paragraph()
        after.paragraph_format.space_after, after.paragraph_format.line_spacing = Pt(2), 0.7

    def _cell(self, cell: _Cell, words: Line, side: str, *, heading: bool) -> None:
        para = cell.paragraphs[0]
        para.paragraph_format.space_after, para.paragraph_format.line_spacing = Pt(0), 1.1
        if side != "left":
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT if side == "right" else WD_ALIGN_PARAGRAPH.CENTER
        if heading:
            cell._tc.get_or_add_tcPr().append(_element("w:shd", val="clear", color="auto", fill=SHADE))
        self._words(para, words, bold=heading)

    def _picture(self, picture: Ready | None, caption: str) -> None:
        if picture is None:
            return
        para = self._doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        natural = picture.width * 9_525  # at 96 dots an inch
        tallest = Cm(19) * picture.width // picture.height
        width = Emu(min(natural, _TEXT_WIDTH, tallest))
        para.add_run().add_picture(io.BytesIO(picture.data), width=width)
        if not caption:
            return
        described = para._p.find(f".//{qn('wp:docPr')}")
        described.set("descr", caption)  # read aloud to people who can't see it
        para.paragraph_format.space_after, para.paragraph_format.keep_with_next = Pt(4), True
        below = self._doc.add_paragraph()
        below.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = below.add_run(caption)
        run.font.size, run.font.color.rgb = Pt(9.5), RGBColor.from_string(SOFT)


class _Numbering:
    """Bullets and numbers of our own: the template's go on counting from one list into the next."""

    _BULLETS = ("•", "–", "▪", "•")  # noqa: RUF001 - bullets, on purpose
    _NUMBERS = ("decimal", "lowerLetter", "lowerRoman", "decimal")

    def __init__(self, doc: Doc) -> None:
        self._root = doc.part.numbering_part.element
        used = [int(each.get(qn("w:abstractNumId"))) for each in self._root.findall(qn("w:abstractNum"))]
        self._points, self._numbers = max(used, default=-1) + 1, max(used, default=-1) + 2
        self._root.insert(0, self._kind(self._points, numbered=False))  # these stand before every `w:num`
        self._root.insert(0, self._kind(self._numbers, numbered=True))
        self._bullets = self._new(self._points)
        self._lists = [self._bullets] * MAX_DEPTH  # the numbered list being written at each depth

    def _kind(self, number: int, *, numbered: bool) -> Any:
        kind = _element("w:abstractNum", abstractNumId=str(number))
        kind.append(_element("w:multiLevelType", val="hybridMultilevel"))
        for depth in range(MAX_DEPTH):
            level = _element("w:lvl", ilvl=str(depth))
            level.append(_element("w:start", val="1"))
            level.append(_element("w:numFmt", val=self._NUMBERS[depth] if numbered else "bullet"))
            level.append(_element("w:lvlText", val=f"%{depth + 1}." if numbered else self._BULLETS[depth]))
            level.append(_element("w:lvlJc", val="left"))
            looks = OxmlElement("w:pPr")
            looks.append(_element("w:ind", left=str(420 * (depth + 1)), hanging="360"))
            level.append(looks)
            kind.append(level)
        return kind

    def _new(self, kind: int, *, start: int | None = None, depth: int = 0) -> int:
        number = 1 + max((int(each.get(qn("w:numId"))) for each in self._root.findall(qn("w:num"))), default=0)
        made = _element("w:num", numId=str(number))
        made.append(_element("w:abstractNumId", val=str(kind)))
        if start is not None:
            again = _element("w:lvlOverride", ilvl=str(depth))
            again.append(_element("w:startOverride", val=str(start)))
            made.append(again)
        self._root.append(made)
        return number

    def apply(self, para: Para, item: Item) -> None:
        number = self._bullets
        if item.number is not None:
            if item.first:
                self._lists[item.depth] = self._new(self._numbers, start=item.number, depth=item.depth)
            number = self._lists[item.depth]
        numbering = para._p.get_or_add_pPr().get_or_add_numPr()
        numbering.get_or_add_ilvl().val = item.depth
        numbering.get_or_add_numId().val = number


def _element(tag: str, text: str | None = None, **attributes: str) -> Any:
    made = OxmlElement(tag)
    if text is not None:
        made.text = text
    for name, value in attributes.items():
        made.set(qn(f"w:{name}"), value)
    return made


# What may follow a paragraph's own `w:pBdr`, `w:shd` and `w:bidi`: Word calls a file with another order damaged.
_LATER = ("w:spacing", "w:ind", "w:contextualSpacing", "w:jc", "w:textAlignment", "w:outlineLvl", "w:rPr", "w:sectPr")
_ORDER = ("w:pBdr", "w:shd", "w:bidi")


def _put(para: Para, made: Any) -> None:
    looks = para._p.get_or_add_pPr()
    mine = next(at for at, name in enumerate(_ORDER) if qn(name) == made.tag)
    after = {qn(name) for name in (*_ORDER[mine + 1 :], *_LATER)}
    place = next((at for at, each in enumerate(looks) if each.tag in after), len(looks))
    looks.insert(place, made)


def _border(para: Para, side: str, *, size: int, space: int) -> None:
    borders = OxmlElement("w:pBdr")
    borders.append(_element(f"w:{side}", val="single", sz=str(size), space=str(space), color=RULE))
    _put(para, borders)


def _dress(looks: Any, *, backwards: bool) -> None:
    """A table's own looks, whole, in the order Word wants them."""
    for old in list(looks):
        looks.remove(old)
    looks.append(_element("w:tblStyle", val="TableNormal"))
    if backwards:
        looks.append(OxmlElement("w:bidiVisual"))
    looks.append(_element("w:tblW", w="5000", type="pct"))
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "bottom", "insideH"):
        borders.append(_element(f"w:{side}", val="single", sz="4", space="0", color=RULE))
    looks.append(borders)
    margins = OxmlElement("w:tblCellMar")
    for side, wide in (("top", 60), ("left", 100), ("bottom", 60), ("right", 100)):
        margins.append(_element(f"w:{side}", w=str(wide), type="dxa"))
    looks.append(margins)
