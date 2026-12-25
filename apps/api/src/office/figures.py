"""A table as people see it, the same in a workbook, on a slide and in a document: how each column shows its
numbers, what each formula comes to, and whether the last row adds the others up."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from src.office import CantMake
from src.office.cells import (
    DAY_FORMAT,
    EMPTY,
    MOMENT_FORMAT,
    Cell,
    Row,
    Value,
    cell_of,
    format_of,
    is_ratio,
    is_total,
    names_another_currency,
    names_something,
    number_format,
    shown,
)
from src.office.formulas import Answer, BadFormula, NotWorkedOut, Place, SheetError, Workbook, moment_of, name_of
from src.office.units import DAY, FIXED, PERCENT, PLAIN, SHARE, UNKNOWN, Units, is_money

MAX_CELL = 32_000  # characters, Excel's own limit is 32,767


@dataclass(frozen=True)
class Seen:
    """One cell: `value` as a sheet holds it (a formula's result), `text` as its format shows it."""

    cell: Cell
    value: Value = None
    look: str = ""
    text: str = ""
    note: str = ""  # what the bot should know about its formula


def grid_of(rows: Sequence[Row], where: str, *, max_rows: int, max_columns: int, argument: str) -> list[list[Cell]]:
    """The cells, the first row as headings. Raises `CantMake` about `argument`."""
    if not any(any(value not in (None, "") for value in row) for row in rows):
        raise CantMake(f"{where} has no rows. Give its rows, the first one with the headings.", argument)
    if len(rows) > max_rows or max(map(len, rows)) > max_columns:
        raise CantMake(f"{where} is too big: at most {max_rows:,} rows and {max_columns} columns.", argument)
    headings = [Cell("text", str(value)) if value not in (None, "") else EMPTY for value in rows[0]]
    grid = [headings, *([cell_of(value) for value in row] for row in rows[1:])]
    for at, row in enumerate(grid):
        for column, cell in enumerate(row):
            if isinstance(cell.value, str) and len(cell.value) > MAX_CELL:
                raise CantMake(f"{name_of(at, column)} in {where} holds too much text for one cell.", argument)
    return grid


def checked(grids: Mapping[str, list[list[Cell]]], argument: str) -> Workbook:
    """Raises `CantMake` when a formula in them is broken."""
    book = Workbook(grids)
    try:
        book.check()
    except BadFormula as error:
        raise CantMake(f"{error} Correct it, or give the number itself.", argument) from None
    return book


class Figures:
    """`argument`: given for a table that isn't a sheet. Nothing works its formulas out later, so one without a
    result here raises `CantMake` about it."""

    def __init__(self, name: str, book: Workbook, *, argument: str = "") -> None:
        self.name, self._book, self._argument = name, book, argument
        self._units = Units(book)
        grid = book.sheets[name]
        self.body = grid[1:]
        self.width = max(map(len, grid))
        self.titles = [str(grid[0][at].value or "") if at < len(grid[0]) else "" for at in range(self.width)]
        self.columns = [
            [row[at] for row in self.body if at < len(row) and row[at].kind != "empty"] for at in range(self.width)
        ]
        pairs = zip(self.titles, self.columns, strict=True)
        self.formats = [number_format(title, cells) for title, cells in pairs]
        self._numbers = [[cell for cell in cells if cell.kind == "number"] for cells in self.columns]  # typed ones
        self._signs = [{cell.sign for cell in cells} for cells in self._numbers]
        self._shares = [bool(cells) and all(cell.percent for cell in cells) for cells in self._numbers]
        self.ends_with_total = is_total(self.body[-1]) if self.body else False

    def holds_amounts(self, at: int) -> bool:
        """Whether this column's cells stand to the right."""
        cells = self.columns[at]
        return bool(cells) and sum(cell.kind in ("number", "formula") for cell in cells) * 2 > len(cells)

    @property
    def words(self) -> str:
        """Some of its words, for the direction they're read in."""
        return " ".join([*self.titles, *(str(cell.value) for cells in self.columns for cell in cells[:5])])

    def seen(self, line: int, at: int) -> Seen:
        """The cell in this line of `body`."""
        row = self.body[line]
        cell = row[at] if at < len(row) else EMPTY
        if cell.kind == "formula":
            return self._formula(cell, Place(self.name, line + 1, at))
        if cell.kind in ("number", "date"):
            look = format_of(cell, self.formats[at])
            return Seen(cell, cell.value, look, shown(cell.value, look))
        return Seen(cell, cell.value, "", shown(cell.value, ""))

    def _formula(self, cell: Cell, place: Place) -> Seen:
        where = f"{self.name}!{name_of(place.row, place.column)}"
        answer: Answer = ""  # nothing shows until a spreadsheet program works it out, rather than a wrong 0
        note = ""
        try:
            answer = self._book.answer(place)
        except SheetError as error:
            answer = str(error)
            note = f"{where} comes to {error}: check its formula, {cell.value}."
        except NotWorkedOut:
            note = f"{where} shows its result once the file is opened in Excel or another program."
        if note and self._argument:
            why = f"comes to {answer}" if answer else "can't be worked out here"
            raise CantMake(
                f"{name_of(place.row, place.column)} in {self.name}, {str(cell.value)[:80]}, {why}. Give the number "
                "itself, or make a workbook (.xlsx).",
                self._argument,
            )
        value = 0 if answer is None else answer
        look = self._look_of(place, value)
        seen: Value = value
        if look in (DAY_FORMAT, MOMENT_FORMAT) and isinstance(value, (int, float)):
            seen = moment_of(value).date() if look == DAY_FORMAT else moment_of(value)
        return Seen(cell, value, look, shown(seen, look), note)

    def _look_of(self, place: Place, answer: str | int | float | bool) -> str:
        """By what the formula counts (`units`), and else as its column's own numbers."""
        column, title = self.formats[place.column], self.titles[place.column]
        if isinstance(answer, (str, bool)):
            return column
        unit = self._units.of(place)
        if unit == DAY:
            if not 61 <= answer < 2_958_466:  # there's no such day in a sheet
                unit = PLAIN
            else:
                return DAY_FORMAT if float(answer).is_integer() else MOMENT_FORMAT
        like, shares = self._numbers[place.column], self._shares[place.column]
        called_so = shares or is_ratio(self._label(place)) or (not like and is_ratio(title))
        if unit == PERCENT or (unit == SHARE and called_so) or (unit == FIXED and shares):
            return "0.0%"
        decimals = (
            "." in column
            or not float(answer).is_integer()
            or (not like and any(cell.decimals and not cell.percent for cell in self._book.cells_in(place)))
        )
        large = column == "0" and abs(answer) > 9_999 and not names_something(title)
        plain = "#,##0.00" if decimals else "#,##0" if large else column
        signs = self._signs[place.column]
        own = next(iter(signs)) if len(signs) == 1 else ""
        sign = unit if is_money(unit) else own if unit in (PLAIN, FIXED, UNKNOWN) else ""
        return f'"{sign}"{plain}' if sign and not names_another_currency(title, sign) else plain

    def _label(self, place: Place) -> str:
        """What stands before it in its row: "Margin"."""
        row = self._book.sheets[place.sheet][place.row][: place.column]
        return next((str(cell.value) for cell in row if cell.kind == "text"), "")


def figures_of(rows: Sequence[Row], where: str, *, max_rows: int, max_columns: int, argument: str) -> Figures:
    """One table that isn't in a workbook."""
    grid = grid_of(rows, where, max_rows=max_rows, max_columns=max_columns, argument=argument)
    return Figures(where, checked({where: grid}, argument), argument=argument)
