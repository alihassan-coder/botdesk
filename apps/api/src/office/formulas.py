"""What a sheet's formulas come to, for the everyday ones.

A made file holds both the formula and its answer. Excel works the answer out again when the file opens, but a
phone's preview, a mail program and the bot itself show what the file holds: so BotDesk works out sums, averages,
simple arithmetic and the like (`FUNCTIONS`). One it can't stays a formula, and shows its answer once it's opened
in a spreadsheet program.

It also keeps a broken file from being made: Excel refuses a whole workbook over one bracket. And it refuses the
functions that send for something when the file is opened (`REACHES_OUT`): what's in the sheet could go with it."""

import contextlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from src.office.cells import Cell

REACHES_OUT = frozenset(
    (
        *("WEBSERVICE", "IMAGE", "IMPORTDATA", "IMPORTXML", "IMPORTHTML", "IMPORTRANGE", "IMPORTFEED", "RTD", "DDE"),
        *("CALL", "REGISTER", "REGISTER.ID", "EXEC", "STOCKHISTORY", "CUBEVALUE", "CUBEMEMBER", "CUBESET"),
        *("SQL.REQUEST", "FILTERXML", "ENCODEURL", "COPILOT", "AI"),
    )
)
MAX_FORMULA = 8_000  # characters, Excel's own limit is 8,192
_MOST_READ = 3_000_000  # cells, for all of a workbook's formulas together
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
        width = max((len(row) for row in grid), default=0)
        return Area(
            sheet=name,
            top=0 if top is None else top,
            left=0 if left is None else left,
            bottom=len(grid) - 1 if bottom is None else bottom,
            right=width - 1 if right is None else right,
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
        if name.upper().removeprefix("_XLFN.") in REACHES_OUT:
            raise BadFormula(f"{name.upper()} sends for something when the file is opened, so it can't be used")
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

    def answer(self, place: Place) -> Answer:
        """Raises `NotWorkedOut` or `SheetError`."""
        if place not in self._answers:
            self._answers[place] = NotWorkedOut()  # while it's worked out, it can't need itself
            self._deep += 1
            try:
                if self._deep <= _DEEPEST and place in self._parsed:
                    self._answers[place] = self._value(self._parsed[place])
            except (NotWorkedOut, SheetError) as error:
                self._answers[place] = error
            except (ValueError, OverflowError, TypeError, IndexError):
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

    def _values(self, area: Area) -> list[Answer]:
        """What stands in these cells, row by row."""
        grid = self.sheets[area.sheet]
        values: list[Answer] = []
        for at in range(area.top, min(area.bottom + 1, len(grid))):
            row = grid[at]
            for column in range(area.left, min(area.right + 1, len(row))):
                self._read += 1
                if self._read > _MOST_READ:
                    raise NotWorkedOut
                values.append(self._cell(Place(area.sheet, at, column), row[column]))
        return values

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
        if name in ("IFERROR", "IFNA") and len(arguments) == 2:
            try:
                return self._value(arguments[0])
            except SheetError:
                return self._value(arguments[1])
        if name in ("COUNTIF", "SUMIF", "AVERAGEIF"):
            return self._where(name, arguments)
        if (function := FUNCTIONS.get(name)) is None:
            raise NotWorkedOut
        return function([self._list(argument) for argument in arguments])

    def _list(self, node: Node) -> list[Answer]:
        return self._values(node[1]) if node[0] == "area" else [self._value(node)]

    def _where(self, name: str, arguments: list[Node]) -> Answer:
        if not 2 <= len(arguments) <= 3:
            raise NotWorkedOut
        looked = self._list(arguments[0])
        wanted = _condition(self._value(arguments[1]))
        fits = [wanted(value) for value in looked]
        if name == "COUNTIF":
            return sum(fits)
        added = self._list(arguments[2]) if len(arguments) == 3 else looked
        chosen = [value for value, fit in zip(added, fits, strict=False) if fit]
        return FUNCTIONS["SUM" if name == "SUMIF" else "AVERAGE"]([chosen])


def serial(day: date) -> float | int:
    """A date as a sheet counts it: days since the end of 1899."""
    moment = day if isinstance(day, datetime) else datetime(day.year, day.month, day.day)
    days = (moment.replace(tzinfo=None) - _EPOCH).total_seconds() / 86_400
    return int(days) if days == int(days) else days


def day_of(value: float) -> date:
    return (_EPOCH + timedelta(days=value)).date()


def _number(value: Answer) -> float | int:
    if value is None:
        return 0
    if isinstance(value, str):
        raise SheetError("#VALUE!")
    return value


def _operate(op: str, left: Answer, right: Answer) -> Answer:
    if op == "&":
        return "".join(_as_text(side) for side in (left, right))
    if op in ("=", "<>"):
        return (_comparable(left) == _comparable(right)) == (op == "=")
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
    return "" if value is None else f"{value:.15g}" if isinstance(value, float) else str(value)


def _comparable(value: Answer) -> Answer:
    return value.lower() if isinstance(value, str) else value


def _condition(wanted: Answer) -> Callable[[Answer], bool]:
    """`">=100"`, `"Paid"`, `3`: what COUNTIF and SUMIF look for."""
    op, rest = "=", wanted
    if isinstance(wanted, str):
        if any(sign in wanted for sign in "*?~"):  # any letters: for Excel to work out
            raise NotWorkedOut
        found = re.match(r"(<=|>=|<>|<|>|=)?(.*)", wanted, re.DOTALL)
        assert found is not None  # it takes anything
        op, rest = found[1] or "=", found[2]
        with contextlib.suppress(ValueError):
            rest = float(found[2])

    def fits(value: Answer) -> bool:
        if op in ("=", "<>"):
            return (_comparable(value) == _comparable(rest)) == (op == "=")
        if isinstance(value, (str, bool)) or value is None or isinstance(rest, str):
            return False
        return bool(_operate(op, value, rest))

    return fits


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
    if len({len(values) for values in lists}) != 1:
        raise SheetError("#VALUE!")
    amounts = [[value if isinstance(value, (int, float)) else 0 for value in values] for values in lists]
    return math.fsum(math.prod(together) for together in zip(*amounts, strict=True))


FUNCTIONS: dict[str, Callable[[Sequence[Sequence[Answer]]], Answer]] = {
    "SUM": _sum,
    "AVERAGE": _average,
    "MEDIAN": _middle,
    "MIN": lambda lists: min(_numbers(lists), default=0),
    "MAX": lambda lists: max(_numbers(lists), default=0),
    "COUNT": lambda lists: len(_numbers(lists)),
    "COUNTA": lambda lists: sum(value is not None for values in lists for value in values),
    "PRODUCT": lambda lists: math.prod(_numbers(lists)),
    "SUMPRODUCT": _sum_of_products,
    "ROUND": _round,
    "ABS": lambda lists: abs(_number(lists[0][0])),
    "INT": lambda lists: math.floor(_number(lists[0][0])),
    "AND": lambda lists: all(_number(value) for values in lists for value in values),
    "OR": lambda lists: any(_number(value) for values in lists for value in values),
    "NOT": lambda lists: not _number(lists[0][0]),
    "CONCATENATE": lambda lists: "".join(_as_text(value) for values in lists for value in values),
    "CONCAT": lambda lists: "".join(_as_text(value) for values in lists for value in values),
}
