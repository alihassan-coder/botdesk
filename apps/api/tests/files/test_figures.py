"""What a made table says its numbers are (ADR 0053): each formula's result and how it's shown. A wrong number is worse
than none, so what isn't certain is left to Excel, and the bot is told."""

import io
import time
from typing import Any

import pytest
from openpyxl import load_workbook

from src.office import CantMake
from src.office.cells import Cell, cell_of, number_format
from src.office.figures import figures_of
from src.office.xlsx import Made, Sheet, make


def _made(rows: list[list[Any]]) -> Made:
    return make([Sheet("S", rows)])


def _shown(rows: list[list[Any]], cell: str) -> str | None:
    """As the sheet shows it; None: nothing until Excel works it out."""
    made = _made(rows)
    if (answer := made.answers.get(f"S!{cell}")) is None:
        assert any(f"S!{cell} shows its result once" in note for note in made.notes)
    return answer


@pytest.mark.parametrize(
    ("heading", "formula", "shown"),
    [
        ("Hourly rate", "=C2/B2", "12.50"),
        ("Change", "=(C2-B2)/B2", "11.50"),
        ("Share", "=B2/C2", "0.08"),
        ("Share %", "=B2/C2", "8.0%"),
        ("Percent done", "=ROUND(B2/C2,2)", "8.0%"),
        ("Growth %", "=C2/B2-1", "1150.0%"),  # over 20 times is still a share when the heading says so
        ("Done %", "=B2/C2*100", "8"),  # it's a percentage already
        ("Done %", "=100*B2/C2", "8"),
        ("Average %", "=SUM(B2:C2)/2", "27"),
        ("Average %", "=SUM(B2:C2)/COUNT(B2:C2)", "27"),
        ("Margin", "=(C2-B2)/C2", "92.0%"),
        ("Margin per unit", "=(C2-B2)/C2", "0.92"),
        ("Rate per cent", "=B2/C2", "8.0%"),
    ],
)
def test_a_division_is_a_percentage_only_when_the_heading_says_so(heading: str, formula: str, shown: str) -> None:
    assert _shown([["What", "Hours", "Pay", heading], ["Ali", 4, 50, formula]], "D2") == shown


def test_a_share_among_amounts_is_no_amount() -> None:
    rows = [["Metric", "Value"], ["Revenue", "$12,000"], ["Profit", "$3,000"], ["Margin", "=B3/B2"]]
    assert _shown(rows, "B4") == "25.0%"
    rows[3][0] = "Part we keep"
    assert _shown(rows, "B4") == "0.25"
    rows[3] = ["How many", "=COUNTA(A2:A3)"]
    assert _shown(rows, "B4") == "2"


def test_typed_shares_say_what_their_formulas_are() -> None:
    rows: list[list[Any]] = [["Region", "Share", "Price"], ["North", "12.5%", "$10"], ["South", "7.5%", "$20"]]
    assert _shown([*rows, ["Both", "=SUM(B2:B3)", "=B2*C3"]], "B4") == "20.0%"
    assert _shown([*rows, ["Both", "=SUM(B2:B3)", "=B2*C3"]], "C4") == "$2.50"
    assert _shown([*rows, ["Both", "=B2/B3*100", 1]], "B4") == "166.67"


@pytest.mark.parametrize(
    ("formula", "shown"),
    [
        ("=SUM(A2:B2)", "47,581"),  # nonsense, but the same nonsense as in Excel, and not a day
        ("=A2+B2", "47,581"),
        ("=A2+30", "2027-01-24"),
        ("=30+A2", "2027-01-24"),
        ("=A2-C2", "2026-12-18"),
        ("=A3-A2", "7"),
        ("=MAX(A2:A3)", "2027-01-01"),
        ("=IF(C2>5,A2,A3)", "2026-12-25"),
        ("=A2+0.25", "2026-12-25 06:00"),
        ("=A2*2", "92,762"),
        ("=B2", "$1,200"),
    ],
)
def test_only_days_reckoned_from_a_day_are_shown_as_one(formula: str, shown: str) -> None:
    rows: list[list[Any]]
    rows = [["Due", "Amount", "Days", "Result"], ["2026-12-25", "$1,200", 7, formula], ["2027-01-01", "$50", 9, 1]]
    assert _shown(rows, "D2") == shown
    rows = [["Due"], ["2026-12-25"], ["=A2+30"], ["=A3+30"]]
    assert _shown(rows, "A4") == "2027-02-23"  # among other days too


SALES: list[list[Any]] = [
    ["Day", "Kind", "Amount", "Ref"],
    ["2026-11-30", "Paid", 10, "0042"],
    ["2026-12-01", "Open", 20, "Q1"],
    ["2026-12-25", "paid", 40],
    [],
    ["2026-12-31", None, 80, 42],
]


@pytest.mark.parametrize(
    ("formula", "shown"),
    [
        ('=SUMIF(A2:A6,">=2026-12-01",C2:C6)', "140"),
        ('=SUMIF(A2:A6,"2026-12-25",C2:C6)', "40"),
        ('=COUNTIF(A2:A6,"<2026-12-25")', "2"),
        ('=SUMIF(A2:A6,">"&A3,C2:C6)', "120"),
        ("=SUMIF(A2:A6,A4,C2:C6)", "40"),
        ('=SUMIF(B2:B6,"Paid",C2:C6)', "50"),
        ('=COUNTIF(B2:B6,"<>Paid")', "3"),  # empty ones aren't "Paid" either
        ('=AVERAGEIF(C2:C6,">15")', "46.67"),
        ('=COUNTIF(D2:D6,"Q1")', "1"),
        # What Excel makes of these depends on more than we know
        ('=COUNTIF(A2:A6,">Dec 2026")', None),
        ('=COUNTIF(A2:A6,">12/1/2026")', None),
        ('=COUNTIF(B2:B6,"")', None),
        ('=COUNTIF(B2:B6,"<>")', None),
        ("=COUNTIF(B2:B6,B6)", None),
        ('=COUNTIF(B2:B6,">M")', None),
        ("=COUNTIF(D2:D6,42)", None),  # "0042" counts too
        ('=COUNTIF(B2:B60,"<>Paid")', None),
        ('=SUMIF(A2:A6,">=2026-12-01",C2:C4)', None),
        ('=COUNTIFS(A2:A6,">=2026-12-01")', None),
    ],
)
def test_conditions_know_days_and_leave_the_doubtful_to_excel(formula: str, shown: str | None) -> None:
    assert _shown([*SALES, ["", "", "", "", formula]], "E7") == shown


@pytest.mark.parametrize(
    ("formula", "shown"),
    [
        ('=IF(B6="","none",B6)', "none"),
        ("=B6=0", "TRUE"),
        ("=0.1+0.2=0.3", "TRUE"),
        ("=TRUE=1", "FALSE"),
        ("=AND(C2:C6)", "TRUE"),  # empty ones don't count
        ("=PRODUCT(B2:B3)", "0"),
        ("=0^-1", "#DIV/0!"),
        ("=10^300*10^300", "#NUM!"),
        ("=IFERROR(C2/0,5)", "5"),
        ("=IFNA(C2/0,5)", "#DIV/0!"),
        ('="Open"+1', "#VALUE!"),
        ('="5"+1', None),  # 6 in Excel
        ('=B2<"Q"', None),
        ('=SUM("5",1)', None),
        ("=ABS(C2:C4)", None),
        ("=COUNT(E8:E9)", None),  # one of them is an error
        ("=" + "+".join(["1"] * 3_000), None),
    ],
)
def test_what_isnt_certain_has_no_result(formula: str, shown: str | None) -> None:
    assert _shown([*SALES, ["", "", "", "", formula], ["", "", "", "", "=1/0"]], "E7") == shown


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ([["A", "B"], ["=B2", "=A2"]], r"A2 on “S”, =B2, is wrong: it needs its own result"),
        ([["A"], [1], ["=SUM(A2:A3)"]], r"A3 on “S”.*needs its own result"),
        ([["A"], [1], ["=SUM(A:A)"]], r"A3 on “S”.*needs its own result"),
        ([["A"], [1], ["=SUMM(A2)"]], r"A3 on “S”.*no function called SUMM"),
        ([["A"], [1], ["=ARRAYFORMULA(A2)"]], "no function called ARRAYFORMULA"),
        ([["A"], [1], ['=TRANSLATE(A2,"en","ur")']], "sends for something"),
    ],
)
def test_a_formula_excel_cant_work_out_either_is_refused(rows: list[list[Any]], why: str) -> None:
    with pytest.raises(CantMake, match=why):
        _made(rows)


def test_a_long_running_total_is_worked_out_or_left_to_excel_but_never_breaks() -> None:
    rows: list[list[Any]] = [["Sales", "So far"], *([f"${at}", f"=SUM(A$2:A{at + 1})"] for at in range(1, 2_500))]
    made = _made(rows)
    kept = load_workbook(io.BytesIO(made.data), data_only=True)["S"]
    assert (kept["B4"].value, kept["B4"].number_format) == (6, '"$"#,##0')
    assert not kept["B2500"].value and any("S!B2500 shows its result once" in note for note in made.notes)
    chain: list[list[Any]] = [["Step"], [1], *([f"=A{at}+1"] for at in range(2, 2_500))]
    began = time.monotonic()
    kept = load_workbook(io.BytesIO(_made(chain).data), data_only=True)["S"]
    assert kept["A2500"].value == 2_499
    assert time.monotonic() - began < 10  # each formula reads what it names, not the sheet


def test_functions_only_excel_works_out_are_kept() -> None:
    made = _made([["A", "B"], [1, "=XLOOKUP(1,A2:A2,A2:A2)"], [2, "=_xlfn.STDEV.S(A2:A3)"], [3, "=TODAY()"]])
    assert len(made.notes) == 3 and not made.answers


def test_a_table_that_isnt_a_sheet_cant_wait_for_excel() -> None:
    def seen(formula: str) -> str:
        rows: list[list[Any]] = [["A"], [1], [formula]]
        return figures_of(rows, "the table", max_rows=9, max_columns=9, argument="slides").seen(1, 0).text

    assert seen("=A2+1") == "2"
    with pytest.raises(CantMake, match=r"A3 in the table.*can't be worked out here.*number itself"):
        seen("=TODAY()")
    with pytest.raises(CantMake, match=r"A3 in the table.*#DIV/0!"):
        seen("=A2/0")


@pytest.mark.parametrize(
    "heading",
    [
        "phone_number",
        "customer_id",
        "customerId",
        "CustomerID",
        "Mobile",
        "Account",
        "account-no",
        "IBAN",
        "Tel",
        "WhatsApp",
    ],
)
def test_what_names_something_has_no_thousands(heading: str) -> None:
    assert number_format(heading, [Cell("number", 923001234567)]) == "0"


@pytest.mark.parametrize("heading", ["Number of units", "Accounts", "Mobiles sold", "Paid", "Notes"])
def test_what_counts_something_has_them(heading: str) -> None:
    assert number_format(heading, [Cell("number", 12_000)]) == "#,##0"


@pytest.mark.parametrize(
    ("raw", "value", "sign"),
    [
        ("($400)", -400, "$"),
        ("(PKR 1,200.50)", -1200.5, "PKR "),
        ("$(400)", -400, "$"),
        ("(1,200)", -1200, ""),
        ("(400)", "(400)", ""),  # a note's number as likely as an amount
        ("(2026)", "(2026)", ""),
        ("1899-05-01", "1899-05-01", ""),  # Excel counts from 1900
        (float("inf"), "inf", ""),
        (float("nan"), "nan", ""),
    ],
)
def test_amounts_as_bookkeepers_write_them_and_what_no_sheet_can_hold(raw: Any, value: Any, sign: str) -> None:
    cell = cell_of(raw)
    assert (cell.value, cell.sign) == (value, sign)
    assert _made([["A"], [raw]]).data
