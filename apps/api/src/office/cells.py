"""What a table's cells mean. A model writes `"1,200.50"`, `"$40"`, `"12%"` or `"2026-12-25"` as often as plain
numbers, and a sheet full of words can't be added up: so those become numbers and dates that look the same. What
only looks like a number stays as it was written: "0042", "+92 300 1234567", a card's 16 digits."""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

Value = str | int | float | bool | date | None
Raw = str | int | float | bool | None
Row = Sequence[Raw]

_SIGNS = r"Rs\.?|PKR|USD|EUR|GBP|AED|SAR|INR|CAD|AUD|CHF|[$€£¥₹₨₽₺₩]"
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_CURRENCY = re.compile(rf"(?<![A-Za-z])(?:{_SIGNS})(?![A-Za-z])")
_MONEY = re.compile(rf"(?P<minus>-)?\s*(?P<sign>{_SIGNS})\s?(?P<minus2>-)?(?P<number>{_NUMBER})")
_IN_BRACKETS = re.compile(
    rf"(?P<sign>{_SIGNS})?\s?\((?P<sign2>{_SIGNS})?\s?(?P<number>{_NUMBER})\s?(?P<sign3>{_SIGNS})?\)"
)
_MONEY_AFTER = re.compile(rf"(?P<minus>-)?(?P<number>{_NUMBER})\s?(?P<sign>{_SIGNS})")
_PLAIN = re.compile(rf"-?(?:{_NUMBER})")
_PERCENT = re.compile(rf"(-?(?:{_NUMBER}))\s?%")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?")
_KEPT_DIGITS = 15  # a sheet rounds longer numbers
# Numbers that name something: 2,026 isn't a year, nor 923,001,234,567 a phone.
_NAMES = re.compile(
    r"\b(?:ids?|no|nr|number(?! of)|code|pin|zip|post ?code|postal|year|phone|telephone|tel|mobile|cell|whats ?app|fax|"
    r"contact|account|acct|a/c|iban|swift|bic|card|sku|ean|upc|isbn|barcode|serial|ref|reference|order|invoice|ticket|"
    r"tracking|passport|cnic|nic|ssn|vat|ntn|plate)\b|#",
    re.IGNORECASE,
)
_RATIO = re.compile(r"%|\bpercent(?:age)?\b|\bper cent\b|\bmargin\b", re.IGNORECASE)
_FOR_EACH = re.compile(r"\bper (?!cent\b)|\beach\b", re.IGNORECASE)  # a margin per unit is money
_JOINS = re.compile(r"[_\-]+|(?<=[a-z\d])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")  # customer_id, customerId, IBANNumber
FIRST_DAY = date(1900, 3, 1)  # a sheet counts from 1900, and has a 29th of February in it that never was

DAY_FORMAT, MOMENT_FORMAT = "yyyy-mm-dd", "yyyy-mm-dd hh:mm"


@dataclass(frozen=True)
class Cell:
    kind: Literal["empty", "text", "number", "yes_no", "date", "formula"]
    value: Value = None
    sign: str = ""  # the currency, as it goes before the number
    decimals: int = 0
    percent: bool = False


EMPTY = Cell("empty")


def cell_of(raw: Raw) -> Cell:
    if raw is None or raw == "":
        return EMPTY
    if isinstance(raw, bool):
        return Cell("yes_no", raw)
    if isinstance(raw, (int, float)):
        return _number(raw) if math.isfinite(raw) else Cell("text", str(raw))
    text = raw.strip()
    if text.startswith("=") and len(text) > 1:
        return Cell("formula", text)
    return _written(text) or Cell("text", raw)


def _number(value: int | float) -> Cell:
    if isinstance(value, float) and value.is_integer() and abs(value) < 10**_KEPT_DIGITS:
        value = int(value)
    if isinstance(value, int) and abs(value) >= 10**_KEPT_DIGITS:
        return Cell("text", str(value))
    text = f"{value:.10f}".rstrip("0") if isinstance(value, float) else ""
    return Cell("number", value, decimals=len(text.partition(".")[2]))


def _written(text: str) -> Cell | None:
    """A number, an amount, a share or a date somebody wrote as words; None: just words."""
    if found := _PERCENT.fullmatch(text):
        number = _parsed(found[1])
        return Cell("number", number / 100, decimals=_decimals(found[1]), percent=True) if number is not None else None
    if found := _MONEY.fullmatch(text) or _MONEY_AFTER.fullmatch(text):
        number = _parsed(found["number"])
        if number is None:
            return None
        minus = found["minus"] or found.groupdict().get("minus2")
        value = -number if minus else number
        return Cell("number", value, sign=_before(found["sign"]), decimals=_decimals(found["number"]))
    if found := _IN_BRACKETS.fullmatch(text):  # as bookkeepers write what's owed
        sign = found["sign"] or found["sign2"] or found["sign3"] or ""
        number = _parsed(found["number"])
        if number is None or not (sign or "," in found["number"] or "." in found["number"]):
            return None  # (3) may as well be a note
        return Cell("number", -number, sign=_before(sign), decimals=_decimals(found["number"]))
    if _PLAIN.fullmatch(text):
        number = _parsed(text)
        return Cell("number", number, decimals=_decimals(text)) if number is not None else None
    try:
        if _DAY.fullmatch(text) and (day := date.fromisoformat(text)) >= FIRST_DAY:
            return Cell("date", day)
        if _MOMENT.fullmatch(text) and (moment := datetime.fromisoformat(text)).date() >= FIRST_DAY:
            return Cell("date", moment)
    except ValueError:  # the 31st of February
        return None
    return None


def _before(sign: str) -> str:
    """The currency as it goes before a number: `$`, `PKR `."""
    return f"{sign} " if sign and (sign[-1].isalpha() or sign.endswith(".")) else sign


def _parsed(text: str) -> int | float | None:
    digits = text.lstrip("-").replace(",", "")
    whole = digits.partition(".")[0]
    if (len(whole) > 1 and whole.startswith("0")) or len(digits.replace(".", "")) > _KEPT_DIGITS:
        return None  # a code, not an amount
    number = float(text.replace(",", ""))
    return int(number) if "." not in digits else number


def _decimals(text: str) -> int:
    return len(text.partition(".")[2])


def number_format(heading: str, cells: Sequence[Cell]) -> str:
    """How a column shows its plain numbers, the same in every row."""
    numbers = [cell for cell in cells if cell.kind == "number" and not cell.percent]
    decimals = max((cell.decimals for cell in numbers), default=0)
    if decimals:
        return "#,##0." + "0" * min(max(decimals, 2), 4)
    years = all(isinstance(cell.value, int) and 1900 <= cell.value <= 2100 for cell in numbers)
    return "0" if (numbers and years) or names_something(heading) else "#,##0"


def format_of(cell: Cell, column: str) -> str:
    """One cell's own format, given its column's (`number_format`)."""
    if cell.kind == "date":
        return MOMENT_FORMAT if isinstance(cell.value, datetime) else DAY_FORMAT
    if cell.percent:
        return "0." + "0" * cell.decimals + "%" if cell.decimals else "0%"
    if cell.sign:
        plain = "#,##0.00" if "." in column else "#,##0"
        return f'"{cell.sign}"{plain}'
    return column


def names_something(heading: str) -> bool:
    """Whether the numbers under it are names, like a phone's: `customer_id`."""
    return _NAMES.search(_JOINS.sub(" ", heading)) is not None


def is_ratio(heading: str) -> bool:
    """Whether it says that what's under it is a percentage. A rate, a share or a change may be anything."""
    return _RATIO.search(heading) is not None and _FOR_EACH.search(heading) is None


def names_another_currency(heading: str, sign: str) -> bool:
    return any(found[0] != sign.strip() for found in _CURRENCY.finditer(heading))


def shown(value: Value, number: str) -> str:
    """The value as its format shows it: for widths, and for tables that aren't sheets."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d %H:%M}"
    if isinstance(value, date):
        return f"{value:%Y-%m-%d}"
    if isinstance(value, str):
        return value
    sign, _, plain = number.rpartition('"')
    decimals = len(plain.partition(".")[2].rstrip("%"))
    if plain.endswith("%"):
        return f"{value * 100:.{decimals}f}%"
    text = f"{abs(value):,.{decimals}f}" if "," in plain else f"{abs(value):.{decimals}f}"
    return ("-" if value < 0 else "") + sign.strip('"') + text


def is_total(row: Sequence[Cell]) -> bool:
    """A table's last line that adds the others up."""
    first = next((cell for cell in row if cell.kind != "empty"), EMPTY)
    return first.kind == "text" and str(first.value).strip().lower().startswith(
        ("total", "grand total", "sum", "subtotal")
    )
