"""The text of Office files a bot reads: a workbook's sheets as rows with their names, a document's paragraphs and
tables, slides by number with their notes. As bounded as the PDF reader (`document_text`), and as distrustful
(`unpack`): what's too long is left out, and the note says so. Call them in a thread."""

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.office import DOCX, PPTX, XLSX
from src.office.unpack import Damaged, Event, TooBig, Unpacked

MAX_TEXT = 2_000_000  # characters: a very long book
MAX_COLUMNS = 200
_MAX_STRINGS, _MAX_STRING_CHARS = 300_000, 30_000_000  # the words of a workbook's cells, which it keeps together
_MAX_CELL = 32_767
_MAX_FORMULAS = 300  # shown next to their results

# With macros or as templates they hold the same parts; nothing in them is ever run.
_MS, _OPEN = "application/vnd.ms-", "application/vnd.openxmlformats-officedocument."
_KINDS = {
    XLSX: XLSX,
    f"{_MS}excel.sheet.macroenabled.12": XLSX,
    f"{_OPEN}spreadsheetml.template": XLSX,
    DOCX: DOCX,
    f"{_MS}word.document.macroenabled.12": DOCX,
    f"{_OPEN}wordprocessingml.template": DOCX,
    PPTX: PPTX,
    f"{_MS}powerpoint.presentation.macroenabled.12": PPTX,
    f"{_OPEN}presentationml.slideshow": PPTX,
    f"{_OPEN}presentationml.template": PPTX,
}
DAMAGED = "This file couldn't be read: it may be damaged, protected with a password, or of an older kind."


@dataclass
class OfficeText:
    text: str = ""
    notes: list[str] = field(default_factory=list)
    holds: dict[str, int] = field(default_factory=dict)  # {"sheet": 2, "row": 14}

    def count(self, what: str, more: int = 1) -> None:
        self.holds[what] = self.holds.get(what, 0) + more

    @property
    def contents(self) -> str:
        """ "2 sheets, 14 rows"."""
        return ", ".join(f"{n:,} {what}{'' if n == 1 else 's'}" for what, n in self.holds.items() if n) or "it's empty"


def is_office(content_type: str) -> bool:
    return _kind(content_type) is not None


def _kind(content_type: str) -> str | None:
    return _KINDS.get(content_type.split(";")[0].strip().lower())


def office_text(data: bytes, content_type: str) -> OfficeText:
    """Never raises for what's in the file."""
    out = _Out()
    found = OfficeText()
    kind = _kind(content_type)
    read = _workbook if kind == XLSX else _document if kind == DOCX else _slides
    try:
        read(Unpacked(data), out, found)
    except TooBig:
        found.notes.append("It's very long: only its first part was read.")
    except (Damaged, RecursionError, MemoryError):
        if not out.parts:
            return OfficeText(notes=[DAMAGED])
        found.notes.append("A part of it is damaged, so it isn't all here.")
    found.text = "\n".join(out.parts).strip()
    if not found.text and not found.notes:
        found.notes.append("There's no text in it.")
    return found


class _Out:
    """The lines so far."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self._left = MAX_TEXT

    def add(self, line: str) -> None:
        self._left -= len(line) + 1
        if self._left < 0:
            raise TooBig
        self.parts.append(line)


# Workbooks


def _workbook(book: Unpacked, out: _Out, found: OfficeText) -> None:
    main = _main_part(book, "xl/workbook.xml")
    related = book.related(main)
    sheets, since_1904 = [], False
    for event, tag, about in book.events(main):
        if event == "start" and tag == "workbookPr":
            since_1904 = about.get("date1904") in ("1", "true")
        elif event == "start" and tag == "sheet":
            sheets.append((about.get("name", ""), about.get("state", "visible"), about.get("id", "")))
    if not sheets:
        raise Damaged("it has no sheets")
    parts = {kind: path for kind, path in related.values()}
    strings = _strings(book, parts.get("sharedStrings", "xl/sharedStrings.xml"))
    looks = _looks(book, parts.get("styles", "xl/styles.xml"))
    reader = _Sheets(strings, looks, datetime(1904, 1, 1) if since_1904 else datetime(1899, 12, 30))
    for name, state, relation in sheets:
        _, path = related.get(relation, ("", ""))
        found.count("sheet")
        out.add(f'--- Sheet "{_one_line(name)}"{" (hidden)" if state != "visible" else ""} ---')
        rows = 0
        for line in reader.rows(book.events(path)):
            out.add(line)
            rows += 1
            found.count("row")
        if not rows:
            out.add("(empty)")
        out.add("")
    if reader.cut:
        found.notes.append(f"Only the first {MAX_COLUMNS} columns were read.")


def _strings(book: Unpacked, path: str) -> list[str]:
    strings: list[str] = []
    words: list[str] = []
    left, inside, sound = _MAX_STRING_CHARS, False, False
    for event, tag, _ in book.events(path):
        if event == "text":
            if inside and not sound:
                words.append(tag)
        elif tag == "t":
            inside = event == "start"
        elif tag == "rPh":  # how to say it, in Japanese
            sound = event == "start"
        elif tag == "si" and event == "end":
            strings.append("".join(words)[:_MAX_CELL])
            left -= len(strings[-1])
            words.clear()
            if left < 0 or len(strings) > _MAX_STRINGS:
                raise TooBig
    return strings


_DATES = {*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)}
_NOT_LETTERS = re.compile(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.')


def _looks(book: Unpacked, path: str) -> list[str]:
    """Of each style of the cells: "date", "percent" or ""."""
    own: dict[int, str] = {}
    looks: list[str] = []
    inside = False
    for event, tag, about in book.events(path):
        if event == "start" and tag == "numFmt":
            code = _NOT_LETTERS.sub("", about.get("formatCode", "")).lower()
            own[_int(about.get("numFmtId"))] = (
                "percent" if "%" in code else "date" if re.search("[ymdhs]", code) else ""
            )
        elif tag == "cellXfs":
            inside = event == "start"
        elif event == "start" and tag == "xf" and inside and len(looks) < 100_000:
            number = _int(about.get("numFmtId"))
            looks.append(own.get(number, "date" if number in _DATES else "percent" if number in (9, 10) else ""))
    return looks


class _Sheets:
    def __init__(self, strings: Sequence[str], looks: Sequence[str], epoch: datetime) -> None:
        self._strings, self._looks, self._epoch = strings, looks, epoch
        self._formulas = _MAX_FORMULAS
        self.cut = False

    def rows(self, events: Iterator[Event]) -> Iterator[str]:
        """`3: Jan | 1200 | 4800 (=B3*4)`: a row with something in it, by its number in the sheet."""
        row: dict[int, str] = {}
        number = column = 0
        about: dict[str, str] = {}
        value: list[str] = []
        formula: list[str] = []
        into: list[str] | None = None
        for event, tag, attributes in events:
            if event == "text":
                if into is not None:
                    into.append(tag)
            elif event == "start":
                if tag == "row":
                    number, column, row = _int(attributes.get("r"), number + 1), -1, {}
                elif tag == "c":
                    about, value, formula = attributes, [], []
                    column = _column(attributes.get("r", ""), column + 1)
                elif tag in ("v", "t"):
                    into = value
                elif tag == "f":
                    into = formula
            elif tag in ("v", "t", "f"):
                into = None
            elif tag == "c":
                if column >= MAX_COLUMNS:
                    self.cut = self.cut or bool(value)
                elif seen := self._cell("".join(value)[:_MAX_CELL], "".join(formula)[:1_000], about):
                    row[column] = seen
            elif tag == "row" and row:
                yield f"{number}: " + " | ".join(row.get(at, "") for at in range(max(row) + 1))

    def _cell(self, value: str, formula: str, about: dict[str, str]) -> str:
        kind = about.get("t", "n")
        if kind == "s":
            at = _int(value, -1)
            shown = self._strings[at] if 0 <= at < len(self._strings) else ""
        elif kind == "b":
            shown = "TRUE" if value.strip() == "1" else "FALSE" if value else ""
        elif kind == "n":
            shown = self._number(value.strip(), _int(about.get("s")))
        else:  # words written in the cell, a formula's words, an error, a date as text
            shown = value
        shown = _one_line(shown)
        if formula and self._formulas > 0:
            self._formulas -= 1
            return f"{shown} (={_one_line(formula)})".strip()
        return shown

    def _number(self, value: str, style: int) -> str:
        look = self._looks[style] if 0 <= style < len(self._looks) else ""
        try:
            number = float(value)
            if look == "date" and 0 <= number < 2_958_466:  # the year 9999
                moment = self._epoch + timedelta(days=number)
                moment = (moment + timedelta(milliseconds=500)).replace(microsecond=0)
                if number < 1:
                    return f"{moment:%H:%M}"
                return f"{moment:%Y-%m-%d}" if number.is_integer() else f"{moment:%Y-%m-%d %H:%M}"
            if look == "percent":
                return f"{number * 100:.10g}%"
            return f"{number:.15g}" if "e" in value.lower() or "." in value else value
        except (ValueError, OverflowError):
            return value


def _column(name: str, otherwise: int) -> int:
    """`C7` is column 2."""
    letters = re.match(r"[A-Za-z]{1,3}", name)
    if letters is None:
        return otherwise
    at = 0
    for letter in letters[0].upper():
        at = at * 26 + ord(letter) - 64
    return at - 1


# Documents


def _document(doc: Unpacked, out: _Out, found: OfficeText) -> None:
    main = _main_part(doc, "word/document.xml")
    if not doc.has(main):
        raise Damaged("it has no text part")
    related = {kind: path for kind, path in doc.related(main).values()}
    headings = _heading_styles(doc, related.get("styles", "word/styles.xml"))
    pictures = _written(doc.events(main), out.add, found, headings)
    for kind, title in (("footnotes", "Footnotes"), ("endnotes", "Endnotes"), ("comments", "Comments")):
        if kind in related:
            lines: list[str] = []
            _written(doc.events(related[kind]), lines.append, OfficeText(), {})
            if text := "\n".join(line for line in lines if line.strip()):
                out.add(f"\n--- {title} ---\n{text}")
    _say_what_is_left_out(found, pictures)


def _heading_styles(doc: Unpacked, path: str) -> dict[str, int]:
    """{"Heading1": 1}: by the name Word knows a style by, its id is in the language of whoever made the file."""
    levels: dict[str, int] = {}
    style = ""
    for event, tag, about in doc.events(path):
        if event == "start" and tag == "style":
            style = about.get("styleId", "")
        elif event == "start" and tag == "name" and style:
            name = about.get("val", "").lower()
            if name == "title":
                levels[style] = 1
            elif found := re.fullmatch(r"heading ([1-6])", name):
                levels[style] = int(found[1])
    return levels


def _written(
    events: Iterator[Event], add: Callable[[str], None], found: OfficeText, headings: dict[str, int]
) -> dict[str, int]:
    """Paragraphs line by line, tables row by row. Returns the pictures and charts it met."""
    left_out: dict[str, int] = {}
    paragraphs: list[list[str]] = []  # one can be inside another: a text box
    starts: list[str] = []  # what goes before each: "## ", "- "
    cells: list[list[str]] = []  # of the row being read
    tables, reading = 0, False

    def finish(line: str) -> None:
        if tables:
            if cells:
                cells[-1].append(line)
        elif line.strip():
            add(line)

    for event, tag, about in events:
        if event == "text":
            if reading and paragraphs:
                paragraphs[-1].append(tag)
        elif event == "start":
            if tag == "p":
                paragraphs.append([])
                starts.append("")
            elif tag == "t":
                reading = True
            elif tag in ("tab", "br", "cr") and paragraphs:
                paragraphs[-1].append("\t" if tag == "tab" and paragraphs[-1] else "\n" if tag != "tab" else "")
            elif tag == "pStyle" and starts and about.get("val", "") in headings:
                starts[-1] = "#" * headings[about["val"]] + " "
            elif tag == "numPr" and starts:
                starts[-1] = starts[-1] or "- "
            elif tag == "tbl":
                tables += 1
                if tables == 1:
                    found.count("table")
            elif tag == "tr" and tables == 1:
                cells.clear()
            elif tag == "tc" and tables == 1:
                cells.append([])
            elif tag in ("pic", "chart"):
                left_out[tag] = left_out.get(tag, 0) + 1
        elif tag == "t":
            reading = False
        elif tag == "p" and paragraphs:
            words, start = "".join(paragraphs.pop()), starts.pop()
            found.count("word", len(words.split()))
            finish(start + words if words.strip() else "")
        elif tag == "tr" and tables == 1:
            add(" | ".join(_one_line(" ".join(cell)) for cell in cells))
        elif tag == "tbl":
            tables -= 1
    return left_out


# Slides


def _slides(deck: Unpacked, out: _Out, found: OfficeText) -> None:
    main = _main_part(deck, "ppt/presentation.xml")
    related = deck.related(main)
    order = [about.get("id", "") for event, tag, about in deck.events(main) if event == "start" and tag == "sldId"]
    paths = [related[each][1] for each in order if each in related]
    if not paths and not deck.has(main):
        raise Damaged("it has no slides")
    left_out: dict[str, int] = {}
    found.holds["slide"] = 0
    for number, path in enumerate(paths, start=1):
        found.count("slide")
        out.add(f"--- Slide {number} ---")
        for kind, count in _written(_with_ids_apart(deck.events(path)), out.add, OfficeText(), {}).items():
            left_out[kind] = left_out.get(kind, 0) + count
        for kind, notes in deck.related(path).values():
            if kind == "notesSlide":
                lines: list[str] = []
                _written(_notes_only(deck.events(notes)), lines.append, OfficeText(), {})
                if text := "\n".join(lines).strip():
                    out.add(f"Notes: {text}")
        out.add("")
    _say_what_is_left_out(found, left_out)


def _with_ids_apart(events: Iterator[Event]) -> Iterator[Event]:
    """A slide without its own number and date in the corner."""
    return _without(events, {"sldNum", "dt", "ftr"})


def _notes_only(events: Iterator[Event]) -> Iterator[Event]:
    return _without(events, {"sldNum", "dt", "ftr", "hdr", "sldImg"})


def _without(events: Iterator[Event], kinds: set[str]) -> Iterator[Event]:
    """The shapes of a slide, less those that stand in a place of one of these kinds."""
    shape: list[Event] | None = None
    leave = False
    for event in events:
        name, tag, about = event
        if name == "start" and tag == "sp":
            shape, leave = [], False
        if shape is None:
            yield event
            continue
        shape.append(event)
        if name == "start" and tag == "ph" and about.get("type") in kinds:
            leave = True
        elif name == "end" and tag == "sp":
            if not leave:
                yield from shape
            shape = None


# Together


def _main_part(packed: Unpacked, otherwise: str) -> str:
    """The part the file starts with: usually, but not always, by the usual name."""
    if packed.has(otherwise):
        return otherwise
    return next((path for kind, path in packed.related("").values() if kind == "officeDocument"), otherwise)


def _say_what_is_left_out(found: OfficeText, kinds: dict[str, int]) -> None:
    names = {"pic": "picture", "chart": "chart"}
    there = [f"{count} {names[kind]}{'' if count == 1 else 's'}" for kind, count in kinds.items()]
    if there:
        found.notes.append(f"It also has {' and '.join(there)}, which aren't in this text.")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _int(text: str | None, otherwise: int = 0) -> int:
    try:
        return int(text or "")
    except ValueError:
        return otherwise
