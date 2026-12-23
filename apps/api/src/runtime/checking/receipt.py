"""The receipt under a reply (ADR 0041 §1, docs/design/proof-and-trust.md): what was done, how BotDesk
knows, and what the checker found. Pure: from what the run did to the `receipt` part people see.

    {"type": "receipt", "checker": {name, model, company, sameCompany, …} | null, "note": "…" | null,
     "disagreement": bool, "offer": {"reader", "name", "company"} | null,
     "rows": [{"state": not_done | not_confirmed | fixed | confirmed | unchecked, "title", "detail", "link",
               "by": botdesk | checker, "count", "actionId", "actionIds", "ask", "undo", "undone"}]}

`checker`: who looked at the very answer people read. `offer`: another company's AI an owner or admin could let
check instead (nobody has answered yet). `ask`: the message that asks the bot to put this right, for a local
agent's work, which isn't sent back by itself. `undo` and `undone` (`services.undo_marks`) are only on a row
about what the bot did, whose `actionIds` are all its calls, oldest first; when a person undoes some, the saved
receipt changes with them (`services.undo_service`).

"Confirmed" is only ever BotDesk's own look-up. What a model thinks is "GPT found …", and a check that
found nothing is a note, never a tick. "Fixed" is only for a problem that a second look at the changed
answer didn't find any more. An action that failed, wasn't allowed or may not have happened says so.

Titles and details can hold words from outside (an email's subject, a page's address, a tool's error): each is
one line, cut short, without characters that hide or turn text around. They're plain text: whoever shows them
escapes them."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from src.runtime.checking.checker import Finding
from src.runtime.checking.choose import CheckerChoice
from src.runtime.checking.record import Action
from src.runtime.checking.sources import SourceCheck
from src.services import undo_marks
from src.services.tool_execution_service import CHECKED_DONE
from src.services.undo_marks import Mark

RECEIPT_PART = "receipt"

RowState = Literal["not_done", "not_confirmed", "fixed", "confirmed", "unchecked"]
_ORDER: tuple[RowState, ...] = ("not_done", "not_confirmed", "fixed", "confirmed", "unchecked")
SEVERAL_ALIKE = 3  # more confirmed calls of one tool than this become one row
MAX_ROWS = 40
TITLE_CHARS = 160
DETAIL_CHARS = 600
ERROR_CHARS = 200  # of what a tool said when it failed
LINK_CHARS = 2_000

NO_WAY = "This app has no way to check it."
COULDNT_LOOK = "BotDesk couldn't look it up."
FAILED = "It failed."
NOT_ALLOWED = "It wasn't allowed, so it never happened."
MAYBE = "BotDesk doesn't know whether this happened: no answer came back. Look before you ask for it again."
ON_THEIR_COMPUTER = "This happened on the computer it works on, where BotDesk can't look."


@dataclass(frozen=True)
class Row:
    state: RowState
    title: str
    detail: str
    link: str | None = None
    by: Literal["botdesk", "checker"] = "botdesk"
    count: int = 1
    action_id: str | None = None
    ask: str | None = None
    marks: Sequence[Mark] = ()  # of the calls it's about, oldest first

    def as_json(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "title": _line(self.title, TITLE_CHARS),
            "detail": _line(self.detail, DETAIL_CHARS),
            "link": _https(self.link),
            "by": self.by,
            "count": self.count,
            "actionId": self.action_id,
            "actionIds": [mark.action_id for mark in self.marks] or ([self.action_id] if self.action_id else []),
            # Sent as a person's message when they press the button: it can't call in another bot.
            "ask": _MENTION.sub("", _line(self.ask, DETAIL_CHARS)) if self.ask else None,
            **(undo_marks.shown(self.marks) if self.marks else {}),
        }


_MENTION = re.compile(r"(?<![\w.])@(?=\w)")
# Control characters, and the ones that turn the reading direction of what follows around.
_UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def _line(text: str, limit: int) -> str:
    text = " ".join(_UNSEEN.sub(" ", text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


@dataclass(frozen=True)
class Verdict:
    """How the check ended."""

    checker: CheckerChoice | None = None  # who looked at the answer people read; None: nobody did
    found_by: CheckerChoice | None = None  # who found what the bot had a chance to fix, in its first answer
    note: str | None = None  # why nobody looked, when somebody should have
    open: Sequence[Finding] = ()  # problems the bot didn't get a chance to fix
    stayed: Sequence[Finding] = ()  # it changed its answer and they're still there: a disagreement
    kept: Sequence[Finding] = ()  # it left its answer as it was: a disagreement too
    fixed: Sequence[Finding] = ()  # a second look at the changed answer doesn't find them any more
    unsure: Sequence[Finding] = ()  # the answer changed since, and nobody looked again
    offer: CheckerChoice | None = None  # who could check instead, if someone said yes
    ask_by_message: bool = False  # the bot isn't asked to fix by itself: people may ask it


def receipt(
    actions: Sequence[Action], sources: SourceCheck, verdict: Verdict, *, bot_name: str
) -> dict[str, Any] | None:
    """The `receipt` part of the reply, or None when there's nothing to say."""
    now, first = verdict.checker, verdict.found_by or verdict.checker
    ask = verdict.ask_by_message
    rows = [
        *(_finding_row(finding, now, "still finds that {problem}.", ask=ask) for finding in verdict.stayed),
        *(
            _finding_row(finding, first, f"found that {{problem}}. {bot_name} looked again and kept its answer.")
            for finding in verdict.kept
        ),
        *(_finding_row(finding, now, "found that {problem}.", ask=ask) for finding in verdict.open),
        *(
            _finding_row(
                finding, first, f"found that {{problem}}. {bot_name} changed its answer, but nobody looked at it again."
            )
            for finding in verdict.unsure
        ),
        *(_fixed_row(finding, first, now, bot_name) for finding in verdict.fixed),
        *_action_rows(actions),
        *_source_rows(sources),
    ]
    if verdict.checker is None and verdict.note is None and all(row.detail == ON_THEIR_COMPUTER for row in rows):
        return None  # nothing to say: an offer alone isn't worth a line, nor are steps the reply lists itself
    offer = verdict.offer
    rows.sort(key=lambda row: _ORDER.index(row.state))
    checker = verdict.checker
    findings = [*verdict.open, *verdict.stayed, *verdict.kept, *verdict.fixed, *verdict.unsure]
    found_nothing = checker is not None and not any(finding.by == "checker" for finding in findings)
    return {
        "type": RECEIPT_PART,
        "checker": checker.as_json() if checker else None,
        "note": f"{checker.name} found nothing wrong." if checker and found_nothing else verdict.note,
        "disagreement": bool(verdict.stayed or verdict.kept),
        "offer": {"reader": offer.reader, "name": offer.name, "company": offer.reader_name} if offer else None,
        "rows": [row.as_json() for row in rows[:MAX_ROWS]],
    }


def _finding_row(finding: Finding, checker: CheckerChoice | None, says: str, *, ask: bool = False) -> Row:
    """`says` ends the sentence that starts with who found it."""
    return Row(
        "not_confirmed",
        finding.title,
        f"{_who(finding, checker)} {says.replace('{problem}', finding.problem)}",
        by="checker" if finding.by == "checker" else "botdesk",
        action_id=finding.action_id,
        ask=f"Please fix this: {finding.problem}." if ask else None,
    )


def _fixed_row(finding: Finding, first: CheckerChoice | None, now: CheckerChoice | None, bot_name: str) -> Row:
    found, looked = _who(finding, first), _who(finding, now)
    return Row(
        "fixed",
        finding.title,
        f"{found} found that {finding.problem}. {bot_name} changed its answer, and {looked} doesn't find it any more.",
        by="checker" if finding.by == "checker" else "botdesk",
        action_id=finding.action_id,
    )


def _who(finding: Finding, checker: CheckerChoice | None) -> str:
    if finding.by != "checker":
        return "BotDesk"
    return checker.name if checker else "Another AI"


# What the bot did


def _action_rows(actions: Sequence[Action]) -> Iterable[Row]:
    """A row per action that changed something, or was to. Alike ones share a row: a dozen clicks no one can
    check aren't a dozen lines, and neither are a local agent's own steps. One that failed and then worked is
    done."""
    done = [action for action in actions if action.changed_something]
    mine = [
        action
        for index, action in enumerate(actions)
        if not action.local
        and (action.changed_something or (action.came_to_nothing and not _worked_after(action, actions[index + 1 :])))
    ]
    if steps := sum(action.local for action in done):
        what = "1 step on its own computer" if steps == 1 else f"{steps} steps on its own computer"
        yield Row("unchecked", what, ON_THEIR_COMPUTER, count=1)
    groups: dict[tuple[str, str, str], list[tuple[Action, Row]]] = {}
    for action in mine:
        row = replace(_action_row(action), marks=(action.mark or Mark(action.execution_id),))
        groups.setdefault((row.state, action.tool, row.detail), []).append((action, row))
    for (state, _, detail), alike in groups.items():
        few = SEVERAL_ALIKE if state == "confirmed" else 1
        if state == "not_confirmed" or len(alike) <= few:
            yield from (row for _, row in alike)
        else:
            title = f"{alike[0][0].title} · {len(alike)} times"
            marks = [mark for _, row in alike for mark in row.marks]
            yield Row(alike[0][1].state, title, detail, count=len(alike), marks=marks)


def _worked_after(action: Action, later: Sequence[Action]) -> bool:
    """The very same call worked on another try. One that nobody knows the end of stays on the list all the same:
    it may have happened twice."""
    if action.outcome == "unknown":
        return False
    return any(other.tool == action.tool and other.args == action.args and other.worked for other in later)


def _action_row(action: Action) -> Row:
    match action.outcome:
        case "unknown":
            return Row("not_confirmed", action.asked, MAYBE, action_id=action.execution_id)
        case "denied":
            return Row("not_done", action.asked, NOT_ALLOWED, action_id=action.execution_id)
        case "failed":
            why = _line(action.error or "", ERROR_CHARS).rstrip(".")
            return Row("not_done", action.asked, f"It failed: {why}." if why else FAILED, action_id=action.execution_id)
    found = action.confirmation or {}
    detail, link = str(found.get("detail") or ""), found.get("link")
    state: RowState = "unchecked"
    if found.get("state") == "confirmed":
        state = "confirmed"
    elif found.get("state") == "not_confirmed":
        state = "not_confirmed"
    elif action.exit_code:
        detail = f"It ran, and ended in an error (exit code {action.exit_code})."
    elif action.result.get("note") == CHECKED_DONE:
        detail = CHECKED_DONE
    elif not detail:
        detail = COULDNT_LOOK if action.can_confirm else NO_WAY
    return Row(state, action.label, detail, link=link, action_id=action.execution_id)


# What the answer is built on


def _source_rows(sources: SourceCheck) -> Iterable[Row]:
    """The links the bot opened and the passages BotDesk found, as one row each. The ones it didn't find are
    findings. A link that only stood in what it read isn't said to be a source: anyone can write one."""
    if opened := sources.opened:
        title = "1 source" if len(opened) == 1 else f"{len(opened)} sources"
        detail = "The bot really opened it." if len(opened) == 1 else "The bot really opened each one."
        yield Row("confirmed", title, detail, link=opened[0].url if len(opened) == 1 else None)
    there = [claim for claim in sources.claims if claim.found]
    numbers, quotes = (sum(claim.kind == kind for claim in there) for kind in ("number", "quote"))
    if there:
        counts = [f"{n} {what}{'' if n == 1 else 's'}" for n, what in ((numbers, "number"), (quotes, "quote")) if n]
        one = "BotDesk found it on the page behind its link."
        several = "BotDesk found each one on the page behind its link."
        yield Row("confirmed", " and ".join(counts), one if len(there) == 1 else several)


def _https(url: str | None) -> str | None:
    """Only a web address people can open, and only a whole one."""
    return url if url and url.startswith("https://") and len(url) <= LINK_CHARS else None


def source_findings(sources: SourceCheck) -> list[Finding]:
    """What BotDesk itself holds against the answer's sources: links nobody saw, and passages and numbers
    that aren't on the page they're linked to."""
    findings = [
        Finding(
            _site(link.url), f"the bot gave a link it never opened: {_shorter(link.url)}", by="botdesk", key=link.url
        )
        for link in sources.not_seen
    ]
    invented = {link.url for link in sources.not_seen}  # nothing to look on: the link itself says it all
    numbers: dict[str, list[str]] = {}
    for claim in sources.not_found:
        if claim.url in invented:
            continue
        if claim.kind == "number":
            numbers.setdefault(claim.url, []).append(claim.text)
            continue
        problem = f"these words aren't in what the bot read at their link: “{_shorter(claim.text)}”"
        findings.append(Finding("Quote", problem, by="botdesk", key=claim.text))
    for url, texts in numbers.items():
        what = f"{texts[0]} isn't" if len(texts) == 1 else f"{', '.join(texts[:5])} aren't"
        problem = f"{what} in what the bot read at the link the answer gives for it: {_shorter(url)}"
        findings.append(
            Finding("Number" if len(texts) == 1 else "Numbers", problem, by="botdesk", key=f"numbers {url}")
        )
    return findings


def _site(url: str) -> str:
    return "Link to " + url.split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")


def _shorter(text: str) -> str:
    return text if len(text) <= 90 else text[:89].rstrip() + "…"
