"""The receipt under a reply (ADR 0041 §1, docs/design/proof-and-trust.md): what was done, how BotDesk
knows, and what the checker found. Pure: from what the run did to the `receipt` part people see.

    {"type": "receipt", "checker": {name, model, company, sameCompany} | null, "note": "…" | null,
     "disagreement": bool,
     "rows": [{"state": not_confirmed | fixed | confirmed | unchecked, "title", "detail", "link",
               "by": botdesk | checker, "count", "actionId"}]}

"Confirmed" is only ever BotDesk's own look-up. What a model thinks is "GPT found …", and a check that
found nothing is a note, never a tick."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from src.runtime.checking.checker import Finding
from src.runtime.checking.choose import CheckerChoice
from src.runtime.checking.record import Action
from src.runtime.checking.sources import SourceCheck

RECEIPT_PART = "receipt"

RowState = Literal["not_confirmed", "fixed", "confirmed", "unchecked"]
_ORDER: tuple[RowState, ...] = ("not_confirmed", "fixed", "confirmed", "unchecked")
SEVERAL_ALIKE = 3  # more confirmed calls of one tool than this become one row
MAX_ROWS = 40

NO_WAY = "This app has no way to check it."
COULDNT_LOOK = "BotDesk couldn't look it up."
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

    def as_json(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "title": self.title,
            "detail": self.detail,
            "link": self.link,
            "by": self.by,
            "count": self.count,
            "actionId": self.action_id,
        }


@dataclass(frozen=True)
class Verdict:
    """How the check ended."""

    checker: CheckerChoice | None = None  # who really looked; None: nobody did
    note: str | None = None  # why nobody did, when somebody should have
    open: Sequence[Finding] = ()  # problems the bot didn't get a chance to fix
    stayed: Sequence[Finding] = ()  # it had its chance and they're still there: a disagreement
    fixed: Sequence[Finding] = ()
    unsure: Sequence[Finding] = ()  # the answer changed since, and nobody looked again


def receipt(
    actions: Sequence[Action], sources: SourceCheck, verdict: Verdict, *, bot_name: str
) -> dict[str, Any] | None:
    """The `receipt` part of the reply, or None when there's nothing to say."""
    unsure = f"found that {{problem}}. {bot_name} has changed its answer, but nobody looked at it again."
    fixed = f"found that {{problem}}. {bot_name} fixed it."
    rows = [
        *(_finding_row(finding, verdict, "still finds that {problem}.") for finding in verdict.stayed),
        *(_finding_row(finding, verdict, "found that {problem}.") for finding in verdict.open),
        *(_finding_row(finding, verdict, unsure) for finding in verdict.unsure),
        *(_finding_row(finding, verdict, fixed, state="fixed") for finding in verdict.fixed),
        *_action_rows(actions),
        *_source_rows(sources),
    ]
    if not rows and verdict.checker is None and verdict.note is None:
        return None
    rows.sort(key=lambda row: _ORDER.index(row.state))
    checker = verdict.checker
    findings = [*verdict.open, *verdict.stayed, *verdict.fixed, *verdict.unsure]
    found_nothing = checker is not None and not any(finding.by == "checker" for finding in findings)
    return {
        "type": RECEIPT_PART,
        "checker": checker.as_json() if checker else None,
        "note": f"{checker.name} found nothing wrong." if checker and found_nothing else verdict.note,
        "disagreement": bool(verdict.stayed),
        "rows": [row.as_json() for row in rows[:MAX_ROWS]],
    }


def _finding_row(finding: Finding, verdict: Verdict, says: str, *, state: RowState = "not_confirmed") -> Row:
    """`says` ends the sentence that starts with who found it."""
    theirs = finding.by == "checker" and verdict.checker is not None
    who = verdict.checker.name if theirs and verdict.checker else "BotDesk"
    return Row(
        state,
        f"{finding.title} corrected" if state == "fixed" else finding.title,
        f"{who} {says.replace('{problem}', finding.problem)}",
        by="checker" if theirs else "botdesk",
        action_id=finding.action_id,
    )


# What the bot did


def _action_rows(actions: Sequence[Action]) -> Iterable[Row]:
    """A row per action that changed something. Alike ones share a row: a dozen clicks no one can check
    aren't a dozen lines, and neither are a local agent's own steps."""
    done = [action for action in actions if action.changed_something]
    mine = [action for action in done if not action.local]
    if steps := len(done) - len(mine):
        what = "1 step on its own computer" if steps == 1 else f"{steps} steps on its own computer"
        yield Row("unchecked", what, ON_THEIR_COMPUTER, count=1)
    groups: dict[tuple[str, str, str], list[tuple[Action, Row]]] = {}
    for action in mine:
        row = _action_row(action)
        groups.setdefault((row.state, action.tool, row.detail), []).append((action, row))
    for (state, _, detail), alike in groups.items():
        few = 1 if state == "unchecked" else SEVERAL_ALIKE
        if state == "not_confirmed" or len(alike) <= few:
            yield from (row for _, row in alike)
        else:
            title = f"{alike[0][0].title} · {len(alike)} times"
            yield Row(alike[0][1].state, title, detail, count=len(alike))


def _action_row(action: Action) -> Row:
    found = action.confirmation or {}
    detail, link = str(found.get("detail") or ""), found.get("link")
    state: RowState = "unchecked"
    if found.get("state") == "confirmed":
        state = "confirmed"
    elif found.get("state") == "not_confirmed":
        state = "not_confirmed"
    elif not detail:
        detail = COULDNT_LOOK if action.can_confirm else NO_WAY
    return Row(state, action.label, detail, link=link, action_id=action.execution_id)


# What the answer is built on


def _source_rows(sources: SourceCheck) -> Iterable[Row]:
    """The links and passages BotDesk found, as one row each. The ones it didn't find are findings."""
    if seen := sources.seen:
        title = "1 source" if len(seen) == 1 else f"{len(seen)} sources"
        detail = "The bot really had it open or in a tool's answer." if len(seen) == 1 else SEEN_ALL
        yield Row("confirmed", title, detail, link=_https(seen[0].url) if len(seen) == 1 else None)
    if quotes := [claim for claim in sources.claims if claim.kind == "quote" and claim.found]:
        title = "1 quote" if len(quotes) == 1 else f"{len(quotes)} quotes"
        yield Row("confirmed", title, "The words are in what the bot read.")


SEEN_ALL = "The bot really had each one open or in a tool's answer."


def _https(url: str) -> str | None:
    return url if url.startswith("https://") else None


def source_findings(sources: SourceCheck) -> list[Finding]:
    """What BotDesk itself holds against the answer's sources. Numbers aren't here: a bot may have worked
    one out, so those go to the checker, who can tell."""
    links = [
        Finding(_site(link.url), f"the bot gave this link without ever seeing it: {link.url}", link.url, by="botdesk")
        for link in sources.not_seen
    ]
    quotes = [
        Finding(
            "A quote", f"these words aren't in anything the bot read: “{_shorter(claim.text)}”", claim.text, "botdesk"
        )
        for claim in sources.not_found
        if claim.kind == "quote"
    ]
    return [*links, *quotes]


def _site(url: str) -> str:
    return "Link to " + url.split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")


def _shorter(text: str) -> str:
    return text if len(text) <= 90 else text[:89].rstrip() + "…"
