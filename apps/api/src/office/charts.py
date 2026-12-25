"""Which columns of a table a chart draws: the same choice in a workbook and on a slide."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from src.office import CantMake
from src.office.cells import Cell, is_total

ChartKind = Literal["none", "column", "bar", "line", "pie"]
MOST_SERIES = 6  # more can't be told apart
_SMALL = re.compile(r"%|\b(share|margin|growth|rate|change|percent)", re.IGNORECASE)  # next to amounts, not to be seen


@dataclass(frozen=True)
class Drawn:
    labels: int  # the column the chart's names come from
    values: tuple[int, ...]  # and those it draws
    rows: int  # how many lines under the headings, without a total


def columns_of(headings: Sequence[str], body: Sequence[Sequence[Cell]], wanted: Sequence[str], where: str) -> Drawn:
    """`wanted`: the headings to draw; empty: every column of amounts that belongs with the first of them.
    `where`: "“Sales”", for the message when it can't."""
    lines = list(body)
    while lines and is_total(lines[-1]):  # it would dwarf the rest
        lines.pop()
    amounts = [at for at in range(len(headings)) if _is_amounts([row[at] for row in lines if at < len(row)])]
    if wanted:
        known = {heading.strip().lower(): at for at, heading in enumerate(headings)}
        chosen = [known[name] for each in wanted if (name := each.strip().lower()) in known]
        if missing := [each for each in wanted if each.strip().lower() not in known]:
            raise CantMake(
                f"There's no column “{missing[0]}” in {where} for the chart. Its columns: {', '.join(headings)}.",
                "chart_columns",
            )
        if words := [headings[at] for at in chosen if at not in amounts]:
            raise CantMake(f"“{words[0]}” holds no numbers, so the chart in {where} can't draw it.", "chart_columns")
        amounts = chosen
    else:
        amounts = _alike(headings, lines, [at for at in amounts if at > 0] or amounts)
    if not lines or not amounts:
        raise CantMake(
            f"The chart in {where} has nothing to draw: it needs a row of headings, names in the first column and "
            "numbers next to them.",
            "chart",
        )
    names = next((at for at in range(len(headings)) if at not in amounts), 0)
    return Drawn(names, tuple(amounts[:MOST_SERIES]), len(lines))


def _is_amounts(cells: Sequence[Cell]) -> bool:
    filled = [cell for cell in cells if cell.kind != "empty"]
    return bool(filled) and all(cell.kind in ("number", "formula") for cell in filled)


def _alike(headings: Sequence[str], lines: Sequence[Sequence[Cell]], columns: Sequence[int]) -> list[int]:
    """Those that share a scale with the first: money isn't drawn next to pieces, nor a share next to either."""

    def scale(at: int) -> tuple[str, bool]:
        cells = [row[at] for row in lines if at < len(row)]
        sign = next((cell.sign for cell in cells if cell.sign), "")
        return sign, any(cell.percent for cell in cells) or _SMALL.search(headings[at]) is not None

    return [at for at in columns if scale(at) == scale(columns[0])]
