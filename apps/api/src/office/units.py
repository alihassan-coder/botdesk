"""What a formula's result is counted in: days, money, a share of one, or plain numbers. That decides how it's shown,
and a guess shows a wrong number: $12.50 an hour as 1250%, a sum of money as a day in 2027. So only what follows from
the cells it names is said; everything else is a plain number.

A unit is a currency's sign as `Cell.sign` has it ("$"), or one of the words below."""

from collections.abc import Sequence
from functools import reduce

from src.office.formulas import Area, Node, Place, Workbook, areas_in

PLAIN = ""
DAY = "day"
PERCENT = "%"  # surely a part of one: it comes from cells written as 12%
SHARE = "share"  # one amount divided by another: a percentage when people call it one
FIXED = "fixed"  # a number written in the formula itself
COUNT = "count"  # how many cells there are
UNKNOWN = "?"
_WORDS = frozenset((PLAIN, DAY, PERCENT, SHARE, FIXED, COUNT, UNKNOWN))
_COUNTERS = frozenset(("COUNT", "COUNTA", "COUNTIF"))
_KEEPS = frozenset(("SUM", "AVERAGE", "MEDIAN", "MIN", "MAX", "ROUND", "ABS", "INT"))  # what they're given
_DEEPEST = 60
_MOST_READ = 300_000  # cells, for all formulas together; the rest are plain numbers


def is_money(unit: str) -> bool:
    return unit not in _WORDS


class Units:
    def __init__(self, book: Workbook) -> None:
        self._book = book
        self._known: dict[Place, str] = {}
        self._deep = 0
        self._read = 0

    def of(self, place: Place) -> str:
        """The unit of the formula in this cell."""
        if place not in self._known:
            self._known[place] = UNKNOWN  # while it's worked out
            self._deep += 1
            try:
                if self._deep <= _DEEPEST:
                    self._known[place] = self._unit(self._book.node(place))
            except RecursionError:
                pass
            finally:
                self._deep -= 1
        return self._known[place]

    def _unit(self, node: Node) -> str:
        match node:
            case ("value", _):
                return FIXED
            case ("negative", inside):
                return self._unit(inside)
            case ("area", Area() as area):
                return _common([*self._units_in(area)])
            case ("op", op, left, right):
                return self._of_two(op, left, right)
            case ("call", name, arguments):
                return self._of_call(name, arguments)
        return UNKNOWN

    def _units_in(self, area: Area) -> set[str]:
        found = set()
        for place, cell in self._book.cells_of(area):
            self._read += 1
            if self._read > _MOST_READ:
                return {UNKNOWN}
            if cell.kind == "number":
                found.add(PERCENT if cell.percent else cell.sign)
            elif cell.kind == "date":
                found.add(DAY)
            elif cell.kind == "formula":
                found.add(self.of(place))
        return found

    def _of_two(self, op: str, left: Node, right: Node) -> str:
        one, other = self._unit(left), self._unit(right)
        match op:
            case "+":
                return _added(one, other)
            case "-":
                if one == other == DAY:
                    return PLAIN  # the days between them
                if other == DAY:
                    return UNKNOWN
                if {one, other} <= {FIXED, PERCENT} and one != other:
                    return PERCENT  # what's left after 5%
                return _added(one, other)
            case "*":
                hundred = ("value", 100)
                return UNKNOWN if hundred in (left, right) else _times(one, other)
            case "/":
                return _divided(one, other, shares=bool(areas_in(left) and areas_in(right)))
        return UNKNOWN

    def _of_call(self, name: str, arguments: Sequence[Node]) -> str:
        if name in _COUNTERS:
            return COUNT
        if name in ("IFERROR", "IFNA"):
            return self._unit(arguments[0])
        if name == "IF":
            return _common([self._unit(each) for each in arguments[1:]])
        if name in ("SUMIF", "AVERAGEIF"):
            return self._summed(self._unit(arguments[-1] if len(arguments) == 3 else arguments[0]))
        if name in ("PRODUCT", "SUMPRODUCT"):
            return reduce(_times, (self._unit(each) for each in arguments))
        if name in _KEEPS:
            units = [self._unit(each) for each in (arguments[:1] if name in ("ROUND", "INT", "ABS") else arguments)]
            return _common(units) if name in ("MIN", "MAX", "ROUND", "INT", "ABS") else self._summed(_common(units))
        return UNKNOWN

    @staticmethod
    def _summed(unit: str) -> str:
        return UNKNOWN if unit == DAY else unit


def _common(units: Sequence[str]) -> str:
    """The unit they all have; a number written in the formula has any."""
    found = {unit for unit in units if unit != FIXED}
    if not found:
        return FIXED if units else PLAIN
    return found.pop() if len(found) == 1 else UNKNOWN


def _added(one: str, other: str) -> str:
    if one == other:
        return UNKNOWN if one == DAY else one
    pair = {one, other}
    if DAY in pair:
        return DAY if pair & {PLAIN, FIXED, COUNT} else UNKNOWN
    if PERCENT in pair:
        return PLAIN if pair & {PLAIN, FIXED} else UNKNOWN  # 1 + 5%, to multiply by
    for loose in (FIXED, PLAIN):
        if loose in pair:
            return next(iter(pair - {loose}))
    return UNKNOWN


def _times(one: str, other: str) -> str:
    pair = {one, other}
    if pair & {DAY, UNKNOWN}:
        return UNKNOWN
    if money := {unit for unit in pair if is_money(unit)}:
        return money.pop() if len(money) == 1 and one != other else UNKNOWN
    if pair == {PERCENT}:
        return PERCENT
    return FIXED if pair == {FIXED} else PLAIN


def _divided(one: str, other: str, *, shares: bool) -> str:
    if DAY in (one, other) or UNKNOWN in (one, other):
        return UNKNOWN
    if other == COUNT and one != COUNT:
        return one  # an average
    if one == PERCENT and other in (PLAIN, FIXED):
        return PERCENT
    if one == other or {one, other} <= {PLAIN, COUNT, FIXED}:
        return SHARE if shares else one if other == FIXED else PLAIN
    return UNKNOWN  # money by a number is a price for one, or money of another country
