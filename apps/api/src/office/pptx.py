"""PowerPoint slides: a title and a few points, with a table, a chart or a picture beside them. Titles, points and
charts are PowerPoint's own, so people go on working with them; the colours and the letters are in the deck's theme."""

import copy
import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_MARKER_STYLE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Emu, Inches, Pt
from xlsxwriter import Workbook

from src.office import CantMake, made_today, settled
from src.office.cells import Row
from src.office.charts import ChartKind, Drawn, columns_of
from src.office.figures import Figures, figures_of
from src.office.look import FONT, INK, LINK, MONO, QUIET, RULE, SERIES, SHADE, SOFT, reads_right_to_left
from src.office.markdown import (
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
    Words,
    line_of,
    plain,
)
from src.office.pictures import Ready

MAX_SLIDES, MAX_ROWS, MAX_COLUMNS = 60, 16, 8
_WIDTH, _HEIGHT = Inches(13.333), Inches(7.5)
_LEFT, _TOP = Inches(0.8), Inches(1.75)
_ROOM = _WIDTH - 2 * _LEFT  # across a slide
_DEEP = Inches(4.95)  # from under the title to the slide's number
_GAP = Inches(0.45)
_BESIDE = Inches(4.6)  # the points, next to something to look at
_SIZES = (20, 18, 16)  # points; more words than fit at the smallest go on to another slide
_LINE = 1.45  # of a point's size, with the space after it
_NO_STYLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
_COVER, _POINTS, _ONLY_TITLE = 0, 1, 5  # the template's own layouts
_CHARTS = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
}


@dataclass(frozen=True)
class Slide:
    title: Line = ()
    bullets: Sequence[tuple[Line, int]] = ()  # each with how deep it stands
    rows: Sequence[Row] = ()
    chart: ChartKind = "none"
    chart_columns: Sequence[str] = ()
    picture: str = ""
    notes: str = ""
    shows: str = ""  # what the picture shows, for who can't see it

    @property
    def empty(self) -> bool:
        return not (self.title or self.bullets or self.rows or self.picture)


def point_of(text: str) -> tuple[Line, int]:
    """`"  - **Two** shops"` as a point one step in."""
    found = re.match(r"([ \t]*)(?:[-*•‣–]\s+)?(.*)", text, re.DOTALL)  # noqa: RUF001 - signs models write
    assert found is not None  # it takes anything
    steps = found[1].replace("\t", "  ")
    return line_of(found[2]), min(len(steps) // 2, 2)


def _goes_on(slide: Slide) -> Slide:
    return Slide(title=(*slide.title, Words(" (continued)")) if slide.title else ())


def slides_of(blocks: Sequence[Block]) -> list[Slide]:
    """A deck written as Markdown: each heading, or a line of its own (`---`), begins a slide. A second table or
    picture under one heading gets a slide of its own too."""
    slides = [first := Slide()]
    for block in blocks:
        slide = slides[-1]
        match block:
            case Heading(_, words):
                slides.append(first := Slide(title=words))
            case Rule():
                slides.append(first := Slide())
            case Item(words, depth):
                slides[-1] = replace(slide, bullets=[*slide.bullets, (words, min(depth, 2))])
            case Paragraph(words, _) | Quote(words):
                slides[-1] = replace(slide, bullets=[*slide.bullets, (words, 0)])
            case Code(text):
                slides[-1] = replace(slide, bullets=[*slide.bullets, ((Words(text, code=True),), 0)])
            case Table(rows):
                if slide.rows:
                    slides.append(_goes_on(first))
                slides[-1] = replace(slides[-1], rows=[[plain(cell) for cell in row] for row in rows])
            case Picture(source, caption):
                if slide.picture:
                    slides.append(_goes_on(first))
                slides[-1] = replace(slides[-1], picture=source, shows=caption)
    return [slide for slide in slides if not slide.empty]


def make(slides: Sequence[Slide], pictures: Mapping[str, Ready], *, title: str) -> tuple[bytes, list[str]]:
    """The slides, and what the bot should know about them. Raises `CantMake` when the call has to change first."""
    slides = [slide for slide in slides if not slide.empty]
    if not slides:
        raise CantMake(
            'Slides are made from `slides`, like [{"title": "Plan", "bullets": ["First", "Then"]}].', "slides"
        )
    if len(slides) > MAX_SLIDES:
        raise CantMake(f"That's {len(slides)} slides, and one file takes {MAX_SLIDES}.", "slides")
    deck = Presentation()
    _look(deck, title)
    notes: list[str] = []
    for at, slide in enumerate(slides):
        page = _Page(deck, pictures, f"slide {at + 1}", notes)
        only_words = not (slide.rows or slide.picture)
        if at == 0 and only_words and len(slides) > 1 and len(slide.bullets) <= 2:
            page.cover(slide)
        else:
            page.draw(slide)
    out = io.BytesIO()
    deck.save(out)
    return settled(out.getvalue()), notes


# The deck's own look: its size, its theme, and where each layout puts things


def _look(deck: Any, title: str) -> None:
    about = deck.core_properties
    about.title, about.author, about.last_modified_by = title[:250], "", ""
    about.created = about.modified = made_today().replace(tzinfo=None)
    wider = _WIDTH / deck.slide_width
    deck.slide_width, deck.slide_height = _WIDTH, _HEIGHT
    master = deck.slide_master
    _theme(master)
    for page in (master, *deck.slide_layouts):
        for shape in page.placeholders:
            if shape._element.spPr.find(qn("a:xfrm")) is not None:
                shape.left, shape.width = Emu(int(shape.left * wider)), Emu(int(shape.width * wider))
    for page in (master, deck.slide_layouts[_POINTS], deck.slide_layouts[_ONLY_TITLE]):
        for shape in page.placeholders:
            kind = shape.placeholder_format.type
            if kind is not None and kind.name == "TITLE":
                _put(shape, _LEFT, Inches(0.55), _ROOM, Inches(1.0))
            elif kind is not None and kind.name in ("BODY", "OBJECT"):
                _put(shape, _LEFT, _TOP, _ROOM, _DEEP)
            elif kind is not None and kind.name == "SLIDE_NUMBER":
                _put(shape, _WIDTH - _LEFT - Inches(1), Inches(6.9), Inches(1), Inches(0.35))
    cover = {shape.placeholder_format.type.name: shape for shape in deck.slide_layouts[_COVER].placeholders}
    _put(cover["CENTER_TITLE"], _LEFT, Inches(2.0), Inches(10.5), Inches(1.9))
    _put(cover["SUBTITLE"], _LEFT, Inches(4.15), Inches(10.5), Inches(1.4))
    cover["CENTER_TITLE"].text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM
    _styles(master, deck.slide_layouts[_COVER])


def _put(shape: Any, left: int, top: int, width: int, height: int) -> None:
    shape.left, shape.top, shape.width, shape.height = (Emu(int(each)) for each in (left, top, width, height))


def _theme(master: Any) -> None:
    part = master.part.part_related_by(RELATIONSHIP_TYPE.THEME)
    theme = parse_xml(part.blob)
    colors = {"dk1": INK, "lt1": "FFFFFF", "dk2": QUIET, "lt2": SHADE, "hlink": LINK, "folHlink": SOFT}
    colors |= {f"accent{at}": color for at, color in enumerate(SERIES[:6], start=1)}
    for name, color in colors.items():
        slot = theme.find(f".//{qn('a:clrScheme')}/{qn(f'a:{name}')}")
        for old in list(slot):
            slot.remove(old)
        slot.append(parse_xml(f'<a:srgbClr {nsdecls("a")} val="{color}"/>'))
    for font in theme.iter(qn("a:latin")):
        font.set("typeface", FONT)
    part._blob = _xml(theme)


def _xml(element: Any) -> bytes:
    return bytes(etree.tostring(element, xml_declaration=True, encoding="UTF-8", standalone=True))


def _styles(master: Any, cover: Any) -> None:
    """The letters of every title and point, where PowerPoint looks for them: in the master."""
    styles = master._element.find(qn("p:txStyles"))
    title = styles.find(f"{qn('p:titleStyle')}/{qn('a:lvl1pPr')}")
    title.set("algn", "l")
    title.find(qn("a:defRPr")).set("sz", "3000")
    title.find(qn("a:defRPr")).set("b", "1")
    for at, size in enumerate((2000, 1800, 1600), start=1):
        level = styles.find(f"{qn('p:bodyStyle')}/{qn(f'a:lvl{at}pPr')}")
        level.find(qn("a:defRPr")).set("sz", str(size))
        level.set("marL", str(285_750 * at + 57_150 * (at - 1)))
        level.set("indent", "-285750")
        space = level.find(qn("a:spcBef"))
        if space is not None:
            space.clear()
            space.append(parse_xml(f'<a:spcPts {nsdecls("a")} val="700"/>'))
    for shape in master.placeholders:
        if shape.placeholder_format.type.name == "TITLE":
            shape.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    for shape in cover.placeholders:
        name = shape.placeholder_format.type.name
        if name in ("CENTER_TITLE", "SUBTITLE"):
            _cover_style(shape, "4400" if name == "CENTER_TITLE" else "2000", INK if name == "CENTER_TITLE" else SOFT)


def _cover_style(shape: Any, size: str, color: str) -> None:
    styles = shape._element.txBody.find(qn("a:lstStyle"))
    for old in list(styles):
        styles.remove(old)
    styles.append(
        parse_xml(
            f'<a:lvl1pPr {nsdecls("a")} marL="0" indent="0" algn="l"><a:buNone/><a:defRPr sz="{size}">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:defRPr></a:lvl1pPr>'
        )
    )


def _color(value: str) -> RGBColor:
    red, green, blue = bytes.fromhex(value)
    return RGBColor(red, green, blue)  # type: ignore[no-untyped-call]


# One slide


@dataclass
class _Page:
    deck: Any
    pictures: Mapping[str, Ready]
    where: str
    left_out: list[str]

    def cover(self, slide: Slide) -> None:
        page = self._new(_COVER, slide, numbered=False)
        bar = page.shapes.add_shape(1, _LEFT + Inches(0.1), Inches(1.75), Inches(0.9), Inches(0.09))
        bar.fill.solid()
        bar.fill.fore_color.rgb = _color(SERIES[0])
        bar.line.fill.background()
        below = page.placeholders[1]
        if slide.bullets:
            _write(below.text_frame, slide.bullets)
        else:
            _remove(below)

    def draw(self, slide: Slide) -> None:
        beside = bool(slide.rows or slide.picture)
        width = _BESIDE if beside else _ROOM
        first, *more = _shares(slide.bullets, width)
        page = self._new(_POINTS if first[1] else _ONLY_TITLE, slide)
        if first[1]:
            body = page.placeholders[1]
            _put(body, _LEFT, _TOP, width, _DEEP)
            _write(body.text_frame, first[1], size=first[0])
        if beside:
            left = _LEFT + width + _GAP if first[1] else _LEFT
            self._visuals(page, slide, left, _WIDTH - _LEFT - left)
        for size, bullets in more:
            again = replace(slide, title=(*slide.title, Words(" (continued)")), notes="")
            page = self._new(_POINTS, again)
            _write(page.placeholders[1].text_frame, bullets, size=size)

    def _new(self, layout: int, slide: Slide, *, numbered: bool = True) -> Any:
        page = self.deck.slides.add_slide(self.deck.slide_layouts[layout])
        _write(page.shapes.title.text_frame, [(slide.title, 0)])
        if len(plain(slide.title)) > 55 and layout != _COVER:
            for run in page.shapes.title.text_frame.paragraphs[0].runs:
                run.font.size = Pt(24)
        if slide.notes:
            page.notes_slide.notes_text_frame.text = slide.notes
        if numbered:
            for shape in self.deck.slide_layouts[layout].placeholders:
                if shape.placeholder_format.type.name == "SLIDE_NUMBER":
                    page.shapes._spTree.append(copy.deepcopy(shape._element))
        return page

    def _visuals(self, page: Any, slide: Slide, left: int, width: int) -> None:
        """What there is to look at: one takes the room, two share it, one above the other."""
        kinds = [kind for kind in ("rows", "picture") if getattr(slide, kind)]
        tall = (_DEEP - _GAP * (len(kinds) - 1)) // len(kinds)
        for at, kind in enumerate(kinds):
            box = (left, _TOP + at * (tall + _GAP), width, tall)
            if kind == "picture":
                self._picture(page, slide, box)
                continue
            limits = {"max_rows": MAX_ROWS if slide.chart == "none" else 200, "max_columns": MAX_COLUMNS}
            figures = figures_of(slide.rows, f"the table on {self.where}", **limits, argument="slides")
            if slide.chart == "none":
                _table(page, figures, box)
            elif missing := _chart(page, figures, slide, box):
                self.left_out.append(
                    f"The chart on {self.where} leaves out {', '.join(missing)}: name what to draw in "
                    "`chart_columns`, or show the rows as a table on a slide of their own."
                )

    def _picture(self, page: Any, slide: Slide, box: tuple[int, int, int, int]) -> None:
        if (picture := self.pictures.get(slide.picture)) is None:
            return
        left, top, width, tall = box
        fits = min(width / picture.width, tall / picture.height, 12_700 * 1.0)
        wide, high = int(picture.width * fits), int(picture.height * fits)
        place = (Emu(left + (width - wide) // 2), Emu(top + (tall - high) // 2), Emu(wide), Emu(high))
        shape = page.shapes.add_picture(io.BytesIO(picture.data), *place)
        shape._element.nvPicPr.cNvPr.set("descr", slide.shows or plain(slide.title) or "Picture")


def _shares(bullets: Sequence[tuple[Line, int]], width: int) -> list[tuple[int, list[tuple[Line, int]]]]:
    """The points for each slide, and their size: as large as fits, and more slides when even small ones don't."""

    def lines(point: tuple[Line, int], size: int) -> float:
        letters = max(8, (Emu(width).pt - 24 * (point[1] + 1)) / (size * 0.5))
        return sum(max(1, -(-len(part) // int(letters))) for part in plain(point[0]).split("\n"))

    def fit(points: Sequence[tuple[Line, int]], size: int) -> bool:
        return sum(lines(point, size) for point in points) * size * _LINE <= Emu(_DEEP).pt

    size = next((size for size in _SIZES if fit(bullets, size)), _SIZES[-1])
    shares: list[list[tuple[Line, int]]] = [[]]
    for point in bullets:
        if shares[-1] and not fit([*shares[-1], point], size):
            shares.append([])
        shares[-1].append(point)
    return [(size, share) for share in shares]


def _write(frame: Any, points: Sequence[tuple[Line, int]], *, size: int = 0) -> None:
    for at, (words, depth) in enumerate(points):
        para = frame.paragraphs[0] if at == 0 else frame.add_paragraph()
        para.level = depth
        if reads_right_to_left(plain(words)):
            para._p.get_or_add_pPr().set("rtl", "1")
            para.alignment = PP_ALIGN.RIGHT
        for part in words:
            for number, text in enumerate(part.text.split("\n")):
                if number:
                    para.add_line_break()
                run = para.add_run()
                run.text = text
                run.font.bold, run.font.italic = part.bold or None, part.italic or None
                if size and size != _SIZES[0]:
                    run.font.size = Pt(max(size - 2 * depth, 12))
                if part.code:
                    run.font.name = MONO
                if part.link:
                    run.hyperlink.address = part.link


def _remove(shape: Any) -> None:
    shape._element.getparent().remove(shape._element)


# Tables and charts


def _table(page: Any, figures: Figures, box: tuple[int, int, int, int]) -> None:
    left, top, width, tall = box
    lines = len(figures.body) + 1
    size = 16 if lines <= 7 else 14 if lines <= 9 else 12 if lines <= 13 else 11
    height = min(Emu(tall) // lines, Pt(size * 2.3))
    shape = page.shapes.add_table(lines, figures.width, Emu(left), Emu(top), Emu(width), Emu(height * lines))
    table = shape.table
    looks = table._tbl.tblPr
    looks.set("bandRow", "0")
    looks.find(qn("a:tableStyleId")).text = _NO_STYLE
    if reads_right_to_left(figures.words):
        looks.set("rtl", "1")
    texts = [
        figures.titles,
        *([figures.seen(line, at).text for at in range(figures.width)] for line in range(lines - 1)),
    ]
    longest = [min(max(len(row[at]) for row in texts), 40) + 3 for at in range(figures.width)]
    for at, letters in enumerate(longest):
        table.columns[at].width = Emu(width * letters // sum(longest))
    for number, row in enumerate(texts):
        table.rows[number].height = Emu(height)
        strong = number == 0 or (figures.ends_with_total and number == lines - 1)
        for at, text in enumerate(row):
            cell = table.cell(number, at)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Inches(0.1)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.RIGHT if figures.holds_amounts(at) else None
            run = para.add_run()
            run.text = text
            run.font.size, run.font.bold = Pt(size), strong
            run.font.color.rgb = _color(INK)
            _line_under(cell, SHADE if number == 0 else "")


def _line_under(cell: Any, fill: str) -> None:
    looks = cell._tc.get_or_add_tcPr()
    looks.append(
        parse_xml(f'<a:lnB {nsdecls("a")} w="6350"><a:solidFill><a:srgbClr val="{RULE}"/></a:solidFill></a:lnB>')
    )
    if fill:
        looks.append(parse_xml(f'<a:solidFill {nsdecls("a")}><a:srgbClr val="{fill}"/></a:solidFill>'))


def _chart(page: Any, figures: Figures, slide: Slide, box: tuple[int, int, int, int]) -> list[str]:
    """Draws it. The headings of the columns that aren't in it, unless the bot chose."""
    drawn = columns_of(figures.titles, figures.body, slide.chart_columns, "this slide's table")
    values = drawn.values[:1] if slide.chart == "pie" else drawn.values
    data = _data(figures, drawn, values)
    left, top, width, tall = box
    shape = page.shapes.add_chart(_CHARTS[slide.chart], Emu(left), Emu(top), Emu(width), Emu(tall), data)
    shape._element.nvGraphicFramePr.cNvPr.set("descr", f"Chart: {', '.join(figures.titles[at] for at in values)}")
    chart = shape.chart
    chart.part.chart_workbook.update_from_xlsx_blob(_numbers_behind(figures, drawn, values))
    shown = {drawn.labels, *values}
    left_out = [] if slide.chart_columns else [name for at, name in enumerate(figures.titles) if at not in shown]
    chart.font.size, chart.font.name = Pt(12), FONT
    chart.font.color.rgb = _color(SOFT)
    chart.has_title = len(values) == 1
    if chart.has_title:
        chart.chart_title.text_frame.text = figures.titles[values[0]]
        run = chart.chart_title.text_frame.paragraphs[0].runs[0]
        run.font.size, run.font.bold, run.font.color.rgb = Pt(14), True, _color(INK)
    chart.has_legend = len(values) > 1 or slide.chart == "pie"
    if chart.has_legend:
        chart.legend.position, chart.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
    plot = chart.plots[0]
    if slide.chart == "pie":
        _slices(plot, drawn.rows)
        return left_out
    for number, series in enumerate(plot.series):
        color = _color(SERIES[number])
        if slide.chart == "line":
            series.smooth = False
            series.format.line.color.rgb, series.format.line.width = color, Pt(2.25)
            series.marker.style, series.marker.size = XL_MARKER_STYLE.CIRCLE, 6
            series.marker.format.fill.solid()
            series.marker.format.fill.fore_color.rgb = color
        else:
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = color
    if slide.chart != "line":
        plot.gap_width, plot.overlap = 60, -5
    amounts, names = chart.value_axis, chart.category_axis
    amounts.major_gridlines.format.line.color.rgb = _color(RULE)
    amounts.format.line.fill.background()
    amounts.tick_labels.number_format = figures.seen(0, values[0]).look or "General"
    amounts.tick_labels.number_format_is_linked = False
    names.format.line.color.rgb = _color(RULE)
    names.has_major_gridlines = False
    if slide.chart == "bar":
        names.reverse_order = True  # the first name on top, as in the table
    return left_out


def _data(figures: Figures, drawn: Drawn, values: Sequence[int]) -> Any:
    data: Any = CategoryChartData()  # type: ignore[no-untyped-call]
    data.categories = [figures.seen(line, drawn.labels).text for line in range(drawn.rows)]
    for at in values:
        cells = [figures.seen(line, at) for line in range(drawn.rows)]
        numbers = [each.value if isinstance(each.value, (int, float)) else None for each in cells]
        data.add_series(figures.titles[at], numbers, number_format=cells[0].look or "General")
    return data


def _numbers_behind(figures: Figures, drawn: Drawn, values: Sequence[int]) -> bytes:
    """The workbook that opens with "Edit data", laid out as python-pptx names its cells in the chart. Its own would
    make a formula of a name that starts with =."""
    out = io.BytesIO()
    book = Workbook(out, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    sheet = book.add_worksheet("Sheet1")
    for line in range(drawn.rows):
        sheet.write_string(line + 1, 0, figures.seen(line, drawn.labels).text)
    for column, at in enumerate(values, start=1):
        sheet.write_string(0, column, figures.titles[at])
        look = book.add_format({"num_format": figures.seen(0, at).look or "General"})
        for line in range(drawn.rows):
            value = figures.seen(line, at).value
            if isinstance(value, (int, float)):
                sheet.write_number(line + 1, column, value, look)
    book.close()
    return out.getvalue()


def _slices(plot: Any, count: int) -> None:
    for at in range(count):
        fill = plot.series[0].points[at].format.fill
        fill.solid()
        fill.fore_color.rgb = _color(SERIES[at % len(SERIES)])
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.show_percentage, labels.show_value = True, False
    labels.position = XL_LABEL_POSITION.OUTSIDE_END
