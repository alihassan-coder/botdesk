"""What a sheet's formulas come to, for the everyday ones.

A made file holds both the formula and its answer. Excel works the answer out again when the file opens, but a
phone's preview, a mail program and the bot itself show what the file holds: so BotDesk works out sums, averages,
simple arithmetic and the like (`FUNCTIONS`). One it can't stays a formula, and shows its answer once it's opened
in a spreadsheet program. So does one whose answer depends on more than we know (what Excel makes of the word "5", or
of "Dec 2026" in a condition): a wrong number is worse than none.

It also keeps a broken file from being made: Excel refuses a whole workbook over one bracket, and has no answer
either for a formula that needs its own result or a function it doesn't know. And it refuses the functions that send
for something when the file is opened (`REACHES_OUT`): what's in the sheet could go with it."""

import math
import re
from bisect import bisect_left
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from src.office.cells import EMPTY, FIRST_DAY, Cell
from src.office.excel_functions import EXCEL_FUNCTIONS

REACHES_OUT = frozenset(
    (
        *("WEBSERVICE", "IMAGE", "IMPORTDATA", "IMPORTXML", "IMPORTHTML", "IMPORTRANGE", "IMPORTFEED", "RTD", "DDE"),
        *("CALL", "REGISTER", "REGISTER.ID", "EXEC", "STOCKHISTORY", "CUBEVALUE", "CUBEMEMBER", "CUBESET"),
        *("SQL.REQUEST", "FILTERXML", "ENCODEURL", "COPILOT", "AI"),
        *("TRANSLATE", "DETECTLANGUAGE", "PY"),
    )
)
MAX_FORMULA = 8_000  # characters, Excel's own limit is 8,192
_MOST_READ = 2_000_000  # cells, for all of a workbook's formulas together
_DEEPEST = 60  # formulas that need each other
_EPOCH = datetime(1899, 12, 30)

_TOKEN = re.compile(
    r"""\s*(?:
      (?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)(?![\dA-Za-z(:!.])
    | (?P<text>"(?:[^"]|"")*")
    | (?P<ref>(?:(?P<sheet>'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?
        (?P<from>\$?[A-Za-z]{1,3}\$?\d{1,7}|\$?[A-Za-z]{1,3}(?=:)|\$?\d{1,7}(?=:))
        (?::(?P<to>\$?[A-Za-z]{1,3}\$?\d{1,7}|\$?[A-Za-z]{1,3}|\$?\d{1,7}))?(?![\w(.!]))
    | (?P<name>[A-Za-z_][\w.]*)
    | (?P<op><>|<=|>=|[-+*/^&=<>%(),{};])
    )""",
    re.VERBOSE,
)
_PLACE = re.compile(r"\$?([A-Za-z]{0,3})\$?(\d*)")

Grid = Sequence[Sequence[Cell]]
Node = tuple[Any, ...]
Answer = float | int | str | bool | None


class BadFormula(ValueError):
    """It can't be written into a file: why, for the bot."""


class NotWorkedOut(Exception):
    """Only a spreadsheet program can answer this one."""


class SheetError(Exception):
    """An answer that is an error in a sheet too: #DIV/0!"""


@dataclass(frozen=True)
class Place:
    sheet: str
    row: int
    column: int


@dataclass(frozen=True)
class Area:
    sheet: str
    top: int
    left: int
    bottom: int
    right: int

    @property
    def one(self) -> bool:
        return self.top == self.bottom and self.left == self.right

    @property
    def shape(self) -> tuple[int, int]:
        return self.bottom - self.top + 1, self.right - self.left + 1


def name_of(row: int, column: int) -> str:
    """`B14` for row 13, column 1."""
    letters = ""
    column += 1
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


# Reading


class _Parser:
    """Excel's own order: comparisons, then &, then + and -, then * and /, then ^, then %."""

    _LEVELS = (("=", "<>", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def __init__(self, formula: str, sheet: str, sheets: Mapping[str, Grid]) -> None:
        self._sheet, self._sheets = sheet, {name.lower(): (name, grid) for name, grid in sheets.items()}
        self._tokens = self._split(formula)
        self._at = 0

    def parse(self) -> Node:
        node = self._level(0)
        if self._at < len(self._tokens):
            kind, value = self._tokens[self._at]
            raise BadFormula(f"“{value}” is in the wrong place" if kind == "op" else "an operator is missing")
        return node

    def _split(self, formula: str) -> list[tuple[str, Any]]:
        if len(formula) > MAX_FORMULA:
            raise BadFormula("it's too long")
        tokens: list[tuple[str, Any]] = []
        at, body = 0, formula[1:].rstrip()
        while at < len(body):
            found = _TOKEN.match(body, at)
            if found is None:
                raise BadFormula(f"it can't be read from “{body[at : at + 20].strip()}”")
            at = found.end()
            if found["ref"]:
                tokens.append(("ref", self._area(found)))
            elif found["text"]:
                tokens.append(("text", found["text"][1:-1].replace('""', '"')))
            elif found["number"]:
                tokens.append(("number", _as_number(found["number"])))
            elif found["name"]:
                tokens.append(("name", found["name"]))
            else:
                tokens.append(("op", found["op"]))
        return tokens

    def _area(self, found: re.Match[str]) -> Area:
        given = (found["sheet"] or "").strip("'").replace("''", "'")
        name, grid = self._sheets.get((given or self._sheet).lower(), ("", ()))
        if not name:
            raise BadFormula(f"there's no sheet called “{given}”")
        (left, top), (right, bottom) = _corner(found["from"]), _corner(found["to"] or found["from"])
        if right is None:  # whole rows
            right = max((len(row) for row in grid), default=0) - 1
        return Area(
            sheet=name,
            top=0 if top is None else top,
            left=0 if left is None else left,
            bottom=len(grid) - 1 if bottom is None else bottom,
            right=right,
        )

    def _next(self) -> tuple[str, Any]:
        return self._tokens[self._at] if self._at < len(self._tokens) else ("end", "")

    def _takes(self, *ops: str) -> str | None:
        kind, value = self._next()
        if kind == "op" and value in ops:
            self._at += 1
            return str(value)
        return None

    def _level(self, level: int) -> Node:
        if level == len(self._LEVELS):
            return self._signed()
        node = self._level(level + 1)
        while op := self._takes(*self._LEVELS[level]):
            node = ("op", op, node, self._level(level + 1))
        return node

    def _signed(self) -> Node:
        if op := self._takes("-", "+"):
            return ("negative", self._signed()) if op == "-" else self._signed()
        node = self._one()
        while self._takes("%"):
            node = ("op", "/", node, ("value", 100))
        return node

    def _one(self) -> Node:
        kind, value = self._next()
        self._at += 1
        if kind in ("number", "text"):
            return ("value", value)
        if kind == "ref":
            return ("area", value)
        if kind == "name":
            return self._named(str(value))
        if (kind, value) == ("op", "("):
            node = self._level(0)
            if not self._takes(")"):
                raise BadFormula("a ( has no )")
            return node
        if (kind, value) == ("op", "{"):  # a list of fixed values: for Excel to work out
            while not self._takes("}"):
                if self._next()[0] == "end":
                    raise BadFormula("a { has no }")
                self._at += 1
            return ("unknown",)
        raise BadFormula("it isn't finished" if kind == "end" else f"“{value}” is in the wrong place")

    def _named(self, name: str) -> Node:
        if not self._takes("("):
            if name.upper() in ("TRUE", "FALSE"):
                return ("value", name.upper() == "TRUE")
            raise BadFormula(f"“{name}” is neither a cell nor a function (words go in quotes)")
        known = name.upper().removeprefix("_XLFN.").removeprefix("_XLWS.")
        if known in REACHES_OUT:
            raise BadFormula(f"{name.upper()} sends for something when the file is opened, so it can't be used")
        if known not in EXCEL_FUNCTIONS:
            raise BadFormula(f"Excel has no function called {name.upper()}")
        arguments: list[Node] = []
        if self._takes(")"):
            return ("call", name.upper(), arguments)
        while True:
            empty = self._next() in (("op", ","), ("op", ")"))
            arguments.append(("value", None) if empty else self._level(0))
            if self._takes(")"):
                return ("call", name.upper(), arguments)
            if self._takes(";"):
                raise BadFormula("put commas between a function's parts, not semicolons")
            if not self._takes(","):
                raise BadFormula("a ( has no )" if self._next()[0] == "end" else "a comma is missing")


def _as_number(text: str) -> int | float:
    return int(text) if text.isdigit() else float(text)


def _corner(name: str) -> tuple[int | None, int | None]:
    """(column, row), from 0; None for a whole column or row."""
    found = _PLACE.fullmatch(name)
    assert found is not None  # the token's own shape
    column = 0
    for letter in found[1].upper():
        column = column * 26 + ord(letter) - 64
    row = int(found[2]) if found[2] else None
    if row == 0 or (row or 0) > 1_048_576 or column > 16_384:
        raise BadFormula(f"there's no cell {name.replace('$', '')}")
    return (column - 1 if column else None), (row - 1 if row else None)


# Working out


@dataclass
class Workbook:
    """The cells of every sheet, and what the formulas in them come to."""

    sheets: Mapping[str, Grid]
    _parsed: dict[Place, Node] = field(default_factory=dict)
    _answers: dict[Place, Answer | Exception] = field(default_factory=dict)
    _read: int = 0
    _deep: int = 0

    def node(self, place: Place) -> Node:
        return self._parsed[place]

    def check(self) -> None:
        """Raises `BadFormula`, with the cell's name, for the first one that would break the file."""
        for sheet, grid in self.sheets.items():
            for at, row in enumerate(grid):
                for column, cell in enumerate(row):
                    if cell.kind != "formula":
                        continue
                    try:
                        node = _Parser(str(cell.value), sheet, self.sheets).parse()
                    except (BadFormula, RecursionError) as error:
                        why = "it's too deep" if isinstance(error, RecursionError) else str(error)
                        where = f"{name_of(at, column)} on “{sheet}”"
                        raise BadFormula(f"The formula in {where}, {str(cell.value)[:80]}, is wrong: {why}.") from None
                    self._parsed[Place(sheet, at, column)] = node
        if (circle := self._circle()) is not None:
            where = f"{name_of(circle.row, circle.column)} on “{circle.sheet}”"
            formula = str(self.sheets[circle.sheet][circle.row][circle.column].value)
            raise BadFormula(
                f"The formula in {where}, {formula[:80]}, is wrong: it needs its own result, directly or through "
                "other cells."
            )

    def _circle(self) -> Place | None:
        """A formula that can't be answered before it's answered."""
        lines: dict[tuple[str, int], list[int]] = {}  # the rows with a formula, in order, of each column
        for place in self._parsed:
            lines.setdefault((place.sheet, place.column), []).append(place.row)
        steps = 0

        def needs(place: Place) -> Iterator[Place]:
            nonlocal steps
            for area in areas_in(self._parsed[place]):
                for column in range(area.left, min(area.right, 16_384) + 1):
                    rows = lines.get((area.sheet, column), [])
                    for row in rows[bisect_left(rows, area.top) :]:
                        steps += 1
                        if row > area.bottom:
                            break
                        yield Place(area.sheet, row, column)

        done: dict[Place, bool] = {}  # False: on the way to it
        for start in self._parsed:
            if start in done:
                continue
            done[start] = False
            way = [(start, needs(start))]
            while way:
                if steps > _MOST_READ:
                    return None  # too many to follow; they aren't worked out here either
                place, others = way[-1]
                for other in others:
                    if other not in done:
                        done[other] = False
                        way.append((other, needs(other)))
                        break
                    if not done[other]:
                        return other
                else:
                    done[place] = True
                    way.pop()
        return None

    def answer(self, place: Place) -> Answer:
        """Raises `NotWorkedOut` or `SheetError`."""
        if place not in self._answers:
            self._answers[place] = NotWorkedOut()  # while it's worked out, it can't need itself
            self._deep += 1
            try:
                if self._deep <= _DEEPEST and place in self._parsed:
                    self._answers[place] = _in_a_cell(self._value(self._parsed[place]))
            except (NotWorkedOut, SheetError) as error:
                self._answers[place] = error
            except (ValueError, OverflowError, TypeError, IndexError, RecursionError):
                pass
            finally:
                self._deep -= 1
        found = self._answers[place]
        if isinstance(found, Exception):
            raise found
        return found

    def cells_in(self, place: Place) -> list[Cell]:
        """Some of the cells a formula names, for how its answer should look."""
        found: list[Cell] = []
        waiting = [self._parsed[place]]
        seen = {place}
        while waiting and len(found) < 200:
            node = waiting.pop()
            if node[0] == "area":
                area = node[1]
                rows = self.sheets[area.sheet][area.top : min(area.bottom + 1, area.top + 20)]
                for at, row in enumerate(rows, start=area.top):
                    for column, cell in enumerate(row[area.left : area.right + 1], start=area.left):
                        found.append(cell)
                        behind = Place(area.sheet, at, column)
                        if cell.kind == "formula" and behind not in seen:  # what that one is worked out from
                            seen.add(behind)
                            waiting.append(self._parsed[behind])
            elif node[0] == "call":
                waiting += node[2]
            elif node[0] in ("op", "negative"):
                waiting += [part for part in node[1:] if isinstance(part, tuple)]
        return found

    def cells_of(self, area: Area) -> Iterator[tuple[Place, Cell]]:
        """Every cell of it down to the sheet's last row, row by row, also those nothing was written in: two areas
        of the same shape stay side by side. It may be long: whoever reads it counts."""
        grid = self.sheets[area.sheet]
        for at in range(area.top, min(area.bottom + 1, len(grid))):
            row = grid[at]
            for column in range(area.left, area.right + 1):
                yield Place(area.sheet, at, column), row[column] if column < len(row) else EMPTY

    def _values(self, area: Area) -> list[Answer]:
        """What stands in these cells, row by row."""
        deep = min(area.bottom + 1, len(self.sheets[area.sheet])) - area.top
        self._read += max(deep, 0) * area.shape[1]  # before the first one is read
        if self._read > _MOST_READ:
            raise NotWorkedOut
        return [self._cell(place, cell) for place, cell in self.cells_of(area)]

    def _cell(self, place: Place, cell: Cell) -> Answer:
        if cell.kind == "formula":
            return self.answer(place)
        return serial(cell.value) if isinstance(cell.value, date) else cell.value

    def _value(self, node: Node) -> Answer:
        match node:
            case ("value", value):
                return value  # type: ignore[no-any-return]
            case ("area", Area(one=True) as area):
                return next(iter(self._values(area)), None)
            case ("negative", inside):
                return -_number(self._value(inside))
            case ("op", op, left, right):
                return _operate(op, self._value(left), self._value(right))
            case ("call", name, arguments):
                return self._call(name, arguments)
        raise NotWorkedOut

    def _call(self, name: str, arguments: list[Node]) -> Answer:
        if name == "IF" and 2 <= len(arguments) <= 3:
            chosen = 1 if _number(self._value(arguments[0])) else 2
            return self._value(arguments[chosen]) if chosen < len(arguments) else False
        if name == "IFERROR" and len(arguments) == 2:
            try:
                return self._value(arguments[0])
            except SheetError:
                return self._value(arguments[1])
        if name == "IFNA" and len(arguments) == 2:  # nothing worked out here comes to #N/A
            return self._value(arguments[0])
        try:
            if name in ("COUNTIF", "SUMIF", "AVERAGEIF"):
                return self._where(name, arguments)
            if (function := FUNCTIONS.get(name)) is None:
                raise NotWorkedOut
            lists = [self._list(argument) for argument in arguments]
        except SheetError:
            if name in _PASS_OVER_ERRORS:
                raise NotWorkedOut from None
            raise
        _check(name, arguments, lists)
        return function(lists)

    def _list(self, node: Node) -> list[Answer]:
        return self._values(node[1]) if node[0] == "area" else [self._value(node)]

    def _where(self, name: str, arguments: list[Node]) -> Answer:
        if not 2 <= len(arguments) <= 3 or any(arguments[at][0] != "area" for at in range(0, len(arguments), 2)):
            raise NotWorkedOut
        looked, added = arguments[0][1], arguments[-1][1] if len(arguments) == 3 else arguments[0][1]
        wanted = _condition(self._value(arguments[1]))
        if looked.shape != added.shape or (wanted.negated and looked.bottom >= len(self.sheets[looked.sheet])):
            raise NotWorkedOut  # Excel takes another area than the one that's written, or counts the empty rows below
        fits = [wanted.fits(value) for value in self._values(looked)]
        if name == "COUNTIF":
            return sum(fits)
        chosen = [value for value, fit in zip(self._values(added), fits, strict=False) if fit]
        return FUNCTIONS["SUM" if name == "SUMIF" else "AVERAGE"]([chosen])


def areas_in(node: Node) -> list[Area]:
    """The cells a formula names."""
    found, waiting = [], [node]
    while waiting:
        now = waiting.pop()
        if now[0] == "area":
            found.append(now[1])
        elif now[0] == "call":
            waiting += now[2]
        else:
            waiting += [part for part in now[1:] if isinstance(part, tuple)]
    return found


# Errors in what these are given don't become their answer; what it is instead differs from one to the other.
_PASS_OVER_ERRORS = frozenset(("COUNT", "COUNTA", "COUNTIF", "SUMIF", "AVERAGEIF"))
# Given a word or yes or no in the formula itself, they count it; in a cell, they pass over it.
_OVER_NUMBERS = frozenset(("SUM", "AVERAGE", "MEDIAN", "MIN", "MAX", "COUNT", "PRODUCT", "SUMPRODUCT", "AND", "OR"))
_OF_ONE_CELL = {"ROUND": 2, "ABS": 1, "INT": 1, "NOT": 1}


def _check(name: str, arguments: Sequence[Node], lists: Sequence[Sequence[Answer]]) -> None:
    """Raises `NotWorkedOut` for what a sheet does in ways of its own."""
    written = [values[0] for argument, values in zip(arguments, lists, strict=True) if argument[0] != "area"]
    if name in _OVER_NUMBERS and any(value is None or isinstance(value, str) for value in written):
        raise NotWorkedOut
    if name in _OVER_NUMBERS - {"AND", "OR"} and any(isinstance(value, bool) for value in written):
        raise NotWorkedOut
    if (most := _OF_ONE_CELL.get(name)) and (len(lists) > most or any(len(values) != 1 for values in lists)):
        raise NotWorkedOut
    if name == "CONCATENATE" and any(len(values) != 1 for values in lists):
        raise NotWorkedOut
    if name == "SUMPRODUCT" and len(lists) > 1:
        shapes = {argument[1].shape if argument[0] == "area" else (1, 1) for argument in arguments}
        if len(shapes) != 1:
            raise NotWorkedOut


def _in_a_cell(value: Answer) -> Answer:
    """As a sheet can hold it."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if not math.isfinite(value):
        raise SheetError("#NUM!")
    return float(value) if abs(value) >= 10**15 else value


def serial(day: date) -> float | int:
    """A date as a sheet counts it: days since the end of 1899."""
    moment = day if isinstance(day, datetime) else datetime(day.year, day.month, day.day)
    days = (moment.replace(tzinfo=None) - _EPOCH).total_seconds() / 86_400
    return int(days) if days == int(days) else days


def moment_of(value: float) -> datetime:
    return _EPOCH + timedelta(seconds=round(value * 86_400))


def _may_be_a_number(text: str) -> bool:
    """A sheet turns words like these into numbers or days, each program and country in its own way."""
    return any(sign.isdigit() for sign in text) and (
        not text.lstrip()[:1].isalpha() or _MONTH.match(text.strip()) is not None
    )


_MONTH = re.compile(r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\W\d]", re.IGNORECASE)


def _number(value: Answer) -> float | int:
    if value is None:
        return 0
    if isinstance(value, str):
        if _may_be_a_number(value):
            raise NotWorkedOut
        raise SheetError("#VALUE!")
    return value


def _operate(op: str, left: Answer, right: Answer) -> Answer:
    if op == "&":
        return "".join(_as_text(side) for side in (left, right))
    if op in ("=", "<>"):
        return _equal(left, right) == (op == "=")
    if op in ("<", ">", "<=", ">=") and any(isinstance(side, (str, bool)) for side in (left, right)):
        raise NotWorkedOut  # words by the alphabet, and after every number
    a, b = _number(left), _number(right)
    match op:
        case "+":
            return a + b
        case "-":
            return a - b
        case "*":
            return a * b
        case "/":
            if b == 0:
                raise SheetError("#DIV/0!")
            return a / b
        case "^":
            if a == 0 and b <= 0:
                raise SheetError("#NUM!" if b == 0 else "#DIV/0!")
            if abs(b) > 1_000 or (a < 0 and b != int(b)):
                raise NotWorkedOut
            return float(a) ** b
        case "<":
            return a < b
        case ">":
            return a > b
        case "<=":
            return a <= b
    return a >= b


def _as_text(value: Answer) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and "e" in (text := f"{value:.15g}"):
        raise NotWorkedOut(text)
    return "" if value is None else f"{value:.15g}" if isinstance(value, float) else str(value)


def _equal(left: Answer, right: Answer) -> bool:
    """As a sheet sees it: an empty cell is 0 and is "", big and small letters are the same, 15 digits count."""
    if left is None or right is None:
        other = right if left is None else left
        return other is None or (other == "" if isinstance(other, str) else other == 0)
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str) and left.lower() == right.lower()
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return left == right or f"{float(left):.15g}" == f"{float(right):.15g}"


_CRITERION = re.compile(r"(<=|>=|<>|<|>|=)?(.*)", re.DOTALL)


@dataclass(frozen=True)
class _Condition:
    """`">=100"`, `"Paid"`, `3`, `">=2026-12-01"`: what COUNTIF and SUMIF look for."""

    op: str
    rest: str | int | float

    @property
    def negated(self) -> bool:
        return self.op == "<>"

    def fits(self, value: Answer) -> bool:
        if isinstance(value, str) and not isinstance(self.rest, str) and _may_be_a_number(value):
            raise NotWorkedOut  # "5" as a word counts as 5 here
        alike = (
            value is not None and not isinstance(value, bool) and isinstance(value, str) == isinstance(self.rest, str)
        )
        if self.op in ("=", "<>"):
            return (alike and _equal(value, self.rest)) == (self.op == "=")
        if isinstance(self.rest, str):
            raise NotWorkedOut
        return alike and bool(_operate(self.op, value, self.rest))


def _condition(wanted: Answer) -> _Condition:
    if wanted is None or isinstance(wanted, bool):
        raise NotWorkedOut
    if not isinstance(wanted, str):
        return _Condition("=", wanted)
    found = _CRITERION.match(wanted)
    assert found is not None  # it takes anything
    op, rest = found[1] or "=", found[2]
    if re.fullmatch(r"-?\d{1,15}(?:\.\d{1,15})?", rest):
        return _Condition(op, float(rest))
    if re.fullmatch(r"\d{4}-\d\d-\d\d", rest):
        try:
            day = date.fromisoformat(rest)
        except ValueError:
            raise NotWorkedOut from None
        if day >= FIRST_DAY:
            return _Condition(op, serial(day))
    # Any letters (*), nothing at all, yes or no, errors, and what may be a number: for Excel to work out.
    if not rest or any(sign in rest for sign in "*?~#") or rest.upper() in ("TRUE", "FALSE") or _may_be_a_number(rest):
        raise NotWorkedOut
    return _Condition(op, rest)


def _numbers(lists: Sequence[Sequence[Answer]]) -> list[float | int]:
    """Words and empty cells don't count, as in a sheet."""
    return [
        value for values in lists for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]


def _average(lists: Sequence[Sequence[Answer]]) -> float:
    if not (numbers := _numbers(lists)):
        raise SheetError("#DIV/0!")
    return math.fsum(numbers) / len(numbers)


def _sum(lists: Sequence[Sequence[Answer]]) -> float | int:
    numbers = _numbers(lists)
    return sum(numbers) if all(isinstance(number, int) for number in numbers) else math.fsum(numbers)


def _middle(lists: Sequence[Sequence[Answer]]) -> float:
    if not (numbers := sorted(_numbers(lists))):
        raise SheetError("#NUM!")
    half = len(numbers) // 2
    return numbers[half] if len(numbers) % 2 else (numbers[half - 1] + numbers[half]) / 2


def _round(lists: Sequence[Sequence[Answer]]) -> float | int:
    """Halves away from zero, as a sheet does it."""
    value, digits = _number(lists[0][0]), int(_number(lists[1][0])) if len(lists) > 1 else 0
    if abs(digits) > 12:
        raise NotWorkedOut
    scale = 10**digits
    rounded = math.copysign(math.floor(abs(value) * scale + 0.5 + 1e-9), value) / scale
    return int(rounded) if digits <= 0 else rounded


def _sum_of_products(lists: Sequence[Sequence[Answer]]) -> float:
    amounts = [[value if _numbers([[value]]) else 0 for value in values] for values in lists]
    return math.fsum(math.prod(map(_number, together)) for together in zip(*amounts, strict=False))


def _truths(lists: Sequence[Sequence[Answer]]) -> list[bool]:
    """Words and empty cells don't count."""
    found = [bool(value) for values in lists for value in values if value is not None and not isinstance(value, str)]
    if not found:
        raise SheetError("#VALUE!")
    return found


FUNCTIONS: dict[str, Callable[[Sequence[Sequence[Answer]]], Answer]] = {
    "SUM": _sum,
    "AVERAGE": _average,
    "MEDIAN": _middle,
    "MIN": lambda lists: min(_numbers(lists), default=0),
    "MAX": lambda lists: max(_numbers(lists), default=0),
    "COUNT": lambda lists: len(_numbers(lists)),
    "COUNTA": lambda lists: sum(value is not None for values in lists for value in values),
    "PRODUCT": lambda lists: math.prod(numbers) if (numbers := _numbers(lists)) else 0,
    "SUMPRODUCT": _sum_of_products,
    "ROUND": _round,
    "ABS": lambda lists: abs(_number(lists[0][0])),
    "INT": lambda lists: math.floor(_number(lists[0][0])),
    "AND": lambda lists: all(_truths(lists)),
    "OR": lambda lists: any(_truths(lists)),
    "NOT": lambda lists: not _number(lists[0][0]),
    "CONCATENATE": lambda lists: "".join(_as_text(value) for values in lists for value in values),
    "CONCAT": lambda lists: "".join(_as_text(value) for values in lists for value in values),
}
