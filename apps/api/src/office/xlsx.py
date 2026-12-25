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
from src.office.cells import Row
from src.office.charts import ChartKind, columns_of
from src.office.figures import Figures, Seen, checked, grid_of
from src.office.formulas import name_of
from src.office.look import FONT, INK, RULE, SERIES, SHADE, SOFT, reads_right_to_left

MAX_SHEETS, MAX_ROWS, MAX_COLUMNS = 20, 10_000, 100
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
    limits = {"max_rows": MAX_ROWS, "max_columns": MAX_COLUMNS}
    grids = {name: grid_of(sheet.rows, f"“{name}”", **limits, argument="sheets") for name, sheet in named.items()}
    book = checked(grids, "sheets")
    out = io.BytesIO()
    made = Made(b"")
    writer = xlsxwriter.Workbook(
        out, {"in_memory": True, "use_future_functions": True, "strings_to_formulas": False, "strings_to_urls": False}
    )
    writer.set_properties({"created": made_today().replace(tzinfo=None)})
    writer.formats[0].set_font_name(FONT)
    looks = _Looks(writer)
    for name, sheet in named.items():
        _Drawing(writer, writer.add_worksheet(name), Figures(name, book), looks, made).draw(sheet)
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
    figures: Figures
    looks: _Looks
    made: Made

    def draw(self, sheet: Sheet) -> None:
        figures = self.figures
        lines, ends = len(figures.body), figures.ends_with_total
        if reads_right_to_left(figures.words):
            self.page.right_to_left()
        widths = [max(_NARROWEST, len(title) + 3) for title in figures.titles]
        shade = {"bold": True, "text_wrap": True, "bg_color": f"#{SHADE}", "bottom": 1, "bottom_color": f"#{RULE}"}
        for at, title in enumerate(figures.titles):
            side = "right" if figures.holds_amounts(at) else "left"
            self.page.write_string(0, at, title, self.looks(**shade, align=side))
        for line, row in enumerate(figures.body):
            total = {"bold": True, "top": 1, "top_color": f"#{SOFT}"} if ends and line == lines - 1 else {}
            for at in range(figures.width if total else len(row)):
                seen = figures.seen(line, at)
                self._write(line + 1, at, seen, total)
                widths[at] = max(widths[at], *(len(words) + 2 for words in seen.text.split("\n")))
        widths = [min(wide, _WIDEST) for wide in widths]
        for at, wide in enumerate(widths):
            self.page.set_column(at, at, wide)
        self.page.freeze_panes(1, 0)
        if lines >= 3 and all(figures.titles):
            self.page.autofilter(0, 0, lines - ends, figures.width - 1)
        self._for_paper()
        if sheet.chart != "none":
            self._chart(sheet, sum(widths))

    def _for_paper(self) -> None:
        self.page.repeat_rows(0)
        self.page.fit_to_pages(1, 0)
        if self.figures.width > 6:
            self.page.set_landscape()

    def _write(self, row: int, at: int, seen: Seen, more: Mapping[str, Any]) -> None:
        kind, value = seen.cell.kind, seen.value
        if kind == "empty":
            if more:
                self.page.write_blank(row, at, None, self.looks(**more))
        elif kind == "formula":
            self.page.write_formula(row, at, str(seen.cell.value), self.looks(num_format=seen.look, **more), value)
            if seen.note:
                self.made.notes.append(seen.note)
            if value != "":
                self.made.answers[f"{self.figures.name}!{name_of(row, at)}"] = seen.text
        elif isinstance(value, str):
            wraps = len(value) > _WIDEST or "\n" in value
            self.page.write_string(row, at, value, self.looks(text_wrap=wraps, **more))
        elif isinstance(value, bool):
            self.page.write_boolean(row, at, value, self.looks(align="left", **more))
        elif isinstance(value, date):
            self.page.write_datetime(row, at, value, self.looks(num_format=seen.look, align="left", **more))
        elif value is not None:
            self.page.write_number(row, at, value, self.looks(num_format=seen.look, **more))

    def _chart(self, sheet: Sheet, width_in_letters: int) -> None:
        name, titles = self.figures.name, self.figures.titles
        drawn = columns_of(titles, self.figures.body, sheet.chart_columns, f"“{name}”")
        values = drawn.values[:1] if sheet.chart == "pie" else drawn.values
        chart = self.writer.add_chart({"type": sheet.chart})
        assert chart is not None  # every kind we offer
        for number, at in enumerate(values):
            chart.add_series(
                {
                    "name": [name, 0, at],
                    "categories": [name, 1, drawn.labels, drawn.rows, drawn.labels],
                    "values": [name, 1, at, drawn.rows, at],
                    **_series_look(sheet.chart, SERIES[number], drawn.rows),
                }
            )
        title = titles[values[0]] if len(values) == 1 else name
        font = {"name": FONT, "size": 10, "color": f"#{SOFT}"}
        chart.set_title(
            {"name": title, "overlay": False, "name_font": {"name": FONT, "size": 13, "bold": True, "color": f"#{INK}"}}
        )
        amounts = {
            "num_font": font,
            "num_format": self.figures.formats[values[0]],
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
        place = (1, len(titles) + 1) if beside else (len(self.figures.body) + 3, 0)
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
