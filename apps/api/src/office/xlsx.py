"""Workbooks: rows in, a sheet people can work with out. The first row is the headings, and stays in sight."""

import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import xlsxwriter
from xlsxwriter.format import Format
from xlsxwriter.workbook import Workbook as Writer
from xlsxwriter.worksheet import Worksheet

from src.office import CantMake, made_today, settled
from src.office.cells import (
    DAY_FORMAT,
    EMPTY,
    Cell,
    Row,
    cell_of,
    format_of,
    is_ratio,
    is_total,
    number_format,
    shown,
)
from src.office.charts import ChartKind, columns_of
from src.office.formulas import Answer, BadFormula, NotWorkedOut, Place, SheetError, Workbook, day_of, name_of
from src.office.look import FONT, INK, RULE, SERIES, SHADE, SOFT, reads_right_to_left

MAX_SHEETS, MAX_ROWS, MAX_COLUMNS = 20, 10_000, 100
MAX_CELL = 32_000  # characters, Excel's own limit is 32,767
_NOT_IN_A_NAME = re.compile(r"[\[\]:*?/\\\x00-\x1f]")
_WIDEST, _NARROWEST = 56, 9
_ANSWERS_TOLD = 20


@dataclass(frozen=True)
class Sheet:
    name: str
    rows: Sequence[Row]
    chart: ChartKind = "none"
    chart_columns: Sequence[str] = ()


@dataclass
class Made:
    data: bytes
    answers: dict[str, str] = field(default_factory=dict)  # as the sheet shows them: {"Sales!B14": "$5,400"}
    notes: list[str] = field(default_factory=list)


def make(sheets: Sequence[Sheet]) -> Made:
    """Raises `CantMake` when the call has to change first."""
    named = _named(sheets)
    grids = {name: _grid(name, sheet.rows) for name, sheet in named.items()}
    book = Workbook(grids)
    try:
        book.check()
    except BadFormula as error:
        raise CantMake(f"{error} Correct it, or give the number itself.", "sheets") from None
    out = io.BytesIO()
    made = Made(b"")
    writer = xlsxwriter.Workbook(
        out, {"in_memory": True, "use_future_functions": True, "strings_to_formulas": False, "strings_to_urls": False}
    )
    writer.set_properties({"created": made_today().replace(tzinfo=None)})
    writer.formats[0].set_font_name(FONT)
    looks = _Looks(writer)
    for name, sheet in named.items():
        _Drawing(writer, writer.add_worksheet(name), name, grids[name], book, looks, made).draw(sheet)
    writer.close()
    made.data = settled(out.getvalue())
    made.answers = dict(list(made.answers.items())[-_ANSWERS_TOLD:])  # the last ones: totals stand at the end
    return made


def _named(sheets: Sequence[Sheet]) -> dict[str, Sheet]:
    if not sheets:
        raise CantMake("A workbook needs at least one sheet with rows.", "sheets")
    if len(sheets) > MAX_SHEETS:
        raise CantMake(f"That's {len(sheets)} sheets, and one workbook takes {MAX_SHEETS}. Make two files.", "sheets")
    named: dict[str, Sheet] = {}
    for number, sheet in enumerate(sheets, start=1):
        clean = " ".join(_NOT_IN_A_NAME.sub(" ", sheet.name).split()).strip("'")[:31].strip() or f"Sheet{number}"
        taken = {name.lower() for name in named}
        name, copy = clean, 2
        while name.lower() in taken or name.lower() == "history":  # Excel keeps that one for itself
            name, copy = f"{clean[:27]} {copy}", copy + 1
        named[name] = sheet
    return named


def _grid(name: str, rows: Sequence[Row]) -> list[list[Cell]]:
    if not any(any(value not in (None, "") for value in row) for row in rows):
        raise CantMake(f"The sheet “{name}” has no rows. Give its rows, the first one with the headings.", "sheets")
    if len(rows) > MAX_ROWS or max(map(len, rows)) > MAX_COLUMNS:
        raise CantMake(f"“{name}” is too big: at most {MAX_ROWS:,} rows and {MAX_COLUMNS} columns.", "sheets")
    headings = [Cell("text", str(value)) if value not in (None, "") else EMPTY for value in rows[0]]
    grid = [headings, *([cell_of(value) for value in row] for row in rows[1:])]
    for at, row in enumerate(grid):
        for column, cell in enumerate(row):
            if isinstance(cell.value, str) and len(cell.value) > MAX_CELL:
                raise CantMake(f"{name_of(at, column)} on “{name}” holds too much text for one cell.", "sheets")
    return grid


class _Looks:
    """The formats, each made once."""

    def __init__(self, writer: Writer) -> None:
        self._writer = writer
        self._made: dict[tuple[tuple[str, Any], ...], Format] = {}

    def __call__(self, **properties: Any) -> Format:
        key = tuple(sorted(properties.items()))
        if key not in self._made:
            base = {"font_name": FONT, "font_size": 11, "font_color": f"#{INK}", "valign": "top"}
            self._made[key] = self._writer.add_format({**base, **properties})
        return self._made[key]


@dataclass
class _Drawing:
    """One sheet."""

    writer: Writer
    page: Worksheet
    name: str
    grid: list[list[Cell]]
    book: Workbook
    looks: _Looks
    made: Made

    def draw(self, sheet: Sheet) -> None:
        headings, body = self.grid[0], self.grid[1:]
        width = max(map(len, self.grid))
        titles = [str(headings[at].value or "") if at < len(headings) else "" for at in range(width)]
        columns = [_column(row[at] for row in body if at < len(row)) for at in range(width)]
        formats = [number_format(title, cells) for title, cells in zip(titles, columns, strict=True)]
        ends = is_total(body[-1]) if body else False
        rows_in_words = " ".join(titles) + " ".join(str(cell.value) for cells in columns for cell in cells[:5])
        if reads_right_to_left(rows_in_words):
            self.page.right_to_left()
        widths = [_NARROWEST] * width
        for at, title in enumerate(titles):
            side = "right" if _are_amounts(columns[at]) else "left"
            head = self.looks(
                bold=True, bg_color=f"#{SHADE}", bottom=1, bottom_color=f"#{RULE}", align=side, text_wrap=True
            )
            self.page.write_string(0, at, title, head)
            widths[at] = max(widths[at], len(title) + 3)
        for number, row in enumerate(body, start=1):
            total = {"bold": True, "top": 1, "top_color": f"#{SOFT}"} if ends and number == len(body) else {}
            for at in range(width if total else len(row)):
                cell = row[at] if at < len(row) else EMPTY
                seen = self._write(number, at, cell, titles[at], formats[at], total)
                widths[at] = max(widths[at], *(len(line) + 2 for line in seen.split("\n")))
        for at, wide in enumerate(widths):
            self.page.set_column(at, at, min(wide, _WIDEST))
        self.page.freeze_panes(1, 0)
        if len(body) >= 3 and all(titles):
            self.page.autofilter(0, 0, len(body) - ends, width - 1)
        self._for_paper(width)
        if sheet.chart != "none":
            self._chart(sheet, titles, body, formats, sum(min(wide, _WIDEST) for wide in widths))

    def _for_paper(self, width: int) -> None:
        self.page.repeat_rows(0)
        self.page.fit_to_pages(1, 0)
        if width > 6:
            self.page.set_landscape()

    def _write(self, row: int, at: int, cell: Cell, title: str, column: str, more: Mapping[str, Any]) -> str:
        """Returns the words it shows, for the column's width."""
        if cell.kind == "empty":
            if more:
                self.page.write_blank(row, at, None, self.looks(**more))
            return ""
        if cell.kind == "text":
            text = str(cell.value)
            self.page.write_string(row, at, text, self.looks(text_wrap=len(text) > _WIDEST or "\n" in text, **more))
            return text
        if cell.kind == "yes_no":
            self.page.write_boolean(row, at, bool(cell.value), self.looks(align="left", **more))
            return "FALSE"
        if cell.kind == "formula":
            return self._formula(row, at, cell, title, column, more)
        look = format_of(cell, column)
        if isinstance(cell.value, date):
            self.page.write_datetime(row, at, cell.value, self.looks(num_format=look, align="left", **more))
        else:
            assert isinstance(cell.value, (int, float))  # what a number holds
            self.page.write_number(row, at, cell.value, self.looks(num_format=look, **more))
        return shown(cell.value, look)

    def _formula(self, row: int, at: int, cell: Cell, title: str, column: str, more: Mapping[str, Any]) -> str:
        place = Place(self.name, row, at)
        where = f"{self.name}!{name_of(row, at)}"
        answer: Answer = ""  # nothing shows until a spreadsheet program works it out, rather than a wrong 0
        try:
            answer = self.book.answer(place)
        except SheetError as error:
            answer = str(error)
            self.made.notes.append(f"{where} comes to {error}: check its formula, {cell.value}.")
        except NotWorkedOut:
            self.made.notes.append(f"{where} shows its result once the file is opened in Excel or another program.")
        look = self._answer_look(place, str(cell.value), title, column, answer)
        value: Any = 0 if answer is None else answer
        self.page.write_formula(row, at, str(cell.value), self.looks(num_format=look, **more), value)
        seen = shown(day_of(value), look) if look == DAY_FORMAT else shown(value, look)
        if value != "":
            self.made.answers[where] = seen
        return seen

    def _answer_look(self, place: Place, formula: str, title: str, column: str, answer: Answer) -> str:
        """As its column's own numbers; when there are none, as the cells it's worked out from."""
        if isinstance(answer, (str, bool)) or answer is None:
            return column
        named = self.book.cells_in(place)
        if is_ratio(title) and "/" in formula and abs(answer) <= 20:
            return "0.0%"
        own = [row[place.column] for row in self.grid[1:] if place.column < len(row)]
        like = [cell for cell in own if cell.kind in ("number", "date")]
        signs = {cell.sign for cell in like or named if cell.kind == "number"}
        if not like and any(cell.kind == "date" for cell in named) and 20_000 < answer < 80_000:
            return DAY_FORMAT
        if like and all(cell.percent for cell in like):
            return "0.0%"
        whole = float(answer).is_integer()
        decimals = "." in column or not whole or (not like and any(cell.decimals for cell in named))
        plain = "#,##0.00" if decimals else "#,##0" if column == "0" and abs(answer) > 9_999 else column
        sign = next(iter(signs)) if len(signs - {""}) == 1 and "/" not in formula else ""
        if not sign and len(signs) == 1 and like:
            sign = next(iter(signs))
        return f'"{sign}"{plain}' if sign else plain

    def _chart(
        self, sheet: Sheet, titles: list[str], body: list[list[Cell]], formats: list[str], width_in_letters: int
    ) -> None:
        drawn = columns_of(titles, body, sheet.chart_columns, f"“{self.name}”")
        values = drawn.values[:1] if sheet.chart == "pie" else drawn.values
        chart = self.writer.add_chart({"type": sheet.chart})
        assert chart is not None  # every kind we offer
        for number, at in enumerate(values):
            chart.add_series(
                {
                    "name": [self.name, 0, at],
                    "categories": [self.name, 1, drawn.labels, drawn.rows, drawn.labels],
                    "values": [self.name, 1, at, drawn.rows, at],
                    **_series_look(sheet.chart, SERIES[number], drawn.rows),
                }
            )
        title = titles[values[0]] if len(values) == 1 else self.name
        font = {"name": FONT, "size": 10, "color": f"#{SOFT}"}
        chart.set_title(
            {"name": title, "overlay": False, "name_font": {"name": FONT, "size": 13, "bold": True, "color": f"#{INK}"}}
        )
        amounts = {
            "num_font": font,
            "num_format": formats[values[0]],
            "major_gridlines": {"visible": True, "line": {"color": f"#{RULE}", "width": 0.5}},
            "line": {"none": True},
        }
        names = {"num_font": font, "line": {"color": f"#{RULE}"}, "major_gridlines": {"visible": False}}
        if sheet.chart == "bar":  # the first name on top, as in the table
            chart.set_x_axis(amounts)
            chart.set_y_axis({**names, "reverse": True})
        elif sheet.chart != "pie":
            chart.set_x_axis(names)
            chart.set_y_axis(amounts)
        alone = len(values) == 1 and sheet.chart != "pie"
        chart.set_legend({"none": True} if alone else {"position": "bottom", "font": font})
        chart.set_chartarea({"border": {"color": f"#{RULE}"}})
        tall = 360 if sheet.chart != "bar" else min(max(300, 80 + drawn.rows * 26), 900)
        chart.set_size({"width": 620, "height": tall})
        beside = width_in_letters <= 110
        place = (1, len(titles) + 1) if beside else (len(body) + 3, 0)
        self.page.insert_chart(*place, chart, {"object_position": 3})


def _series_look(kind: ChartKind, color: str, points: int) -> dict[str, Any]:
    if kind == "line":
        marker = {"type": "circle", "size": 5, "fill": {"color": f"#{color}"}, "border": {"color": "#FFFFFF"}}
        return {"line": {"color": f"#{color}", "width": 2.25}, "marker": marker if points <= 24 else {"type": "none"}}
    if kind == "pie":
        colors = [SERIES[at % len(SERIES)] for at in range(points)]
        slices = [{"fill": {"color": f"#{each}"}, "border": {"color": "#FFFFFF"}} for each in colors]
        labels = {"percentage": True, "position": "outside_end", "font": {"name": FONT, "color": f"#{INK}"}}
        return {"points": slices, "data_labels": labels}
    return {"fill": {"color": f"#{color}"}, "gap": 60, "overlap": -5}


def _column(cells: Any) -> list[Cell]:
    return [cell for cell in cells if cell.kind != "empty"]


def _are_amounts(cells: Sequence[Cell]) -> bool:
    return bool(cells) and sum(cell.kind in ("number", "formula") for cell in cells) * 2 > len(cells)
