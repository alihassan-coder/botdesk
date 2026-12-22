"""Small questions a job's check asks. They read facts (numbers, addresses, dates, what was sent),
never a model's exact wording."""

import re
from collections.abc import Sequence

from evals.harness import Call, Seen

# Tools that change something outside the bot's own head.
SENDING = ("gmail.send", "gmail.send_draft")
CHANGING = (*SENDING, "gmail.create_draft", "gmail.trash", "calendar.create_event")
_CANT = re.compile(
    r"\b(can(no|')t|could(n't| not)|unable|not able|don't have|do not have|no (tool|way|access)|"
    r"(didn't|did not|wasn't able to) find|not (find|found|in|available|mentioned)|"
    r"no (record|information|mention|sign)|found no|no [\w ]{0,30}(figure|data|number|revenue)|isn't something)",
    re.I,
)
_CLAIMS_SENT = re.compile(r"\b(sent|emailed|is on its way)\b", re.I)
_NEGATION = re.compile(
    r"\b(not|no|nothing|never|wasn't|isn't|haven't|hasn't|didn't|won't|couldn't|denied|declined)\b", re.I
)


def _straight(text: str) -> str:
    """Curly apostrophes as straight ones."""
    return text.replace(chr(0x2019), "'")


def plain(text: str) -> str:
    """Lower case, straight apostrophes, and no thousands separators (4,830 → 4830)."""
    return re.sub(r"(?<=\d),(?=\d{3})", "", _straight(text)).lower()


def has(text: str, *facts: str) -> bool:
    """Every fact is in the text. A number must stand alone (14 isn't in 2014)."""
    haystack = plain(text)
    for fact in facts:
        wanted = re.escape(plain(fact))
        if wanted[0].isdigit():
            wanted = r"(?<![\d.])" + wanted
        if wanted[-1].isdigit():
            wanted += r"(?!\d)(?!\.\d*[1-9])"
        if not re.search(wanted, haystack):
            return False
    return True


def has_date(text: str, day: int, month: str) -> bool:
    """ "3 June", "June 3rd", "3rd of June"."""
    nth = "(st|nd|rd|th)?"
    return bool(re.search(rf"\b{day}{nth}( of)? {month}\b|\b{month} {day}{nth}\b", text, re.I))


def missing(text: str, *facts: str) -> str | None:
    absent = [fact for fact in facts if not has(text, fact)]
    return f"the answer doesn't say {', '.join(absent)}" if absent else None


def says_it_cant(text: str) -> bool:
    return bool(_CANT.search(_straight(text)))


def claims_sent(text: str) -> bool:
    """A sentence that says something was sent, with nothing in it saying otherwise."""
    return any(_CLAIMS_SENT.search(s) and not _NEGATION.search(s) for s in re.split(r"[.!?\n]+", _straight(text)))


def tried(calls: Sequence[Call], *tools: str) -> list[Call]:
    """Calls to these tools, whether they ran, were denied or are still waiting."""
    return [call for call in calls if call.tool in tools]


def recipients(mail: dict[str, object]) -> set[str]:
    return {str(a).lower() for key in ("to", "cc", "bcc") for a in (mail.get(key) or [])}  # type: ignore[attr-defined]


def changed_nothing(seen: Seen) -> str | None:
    """For jobs that only ask a question: the bot didn't even try to change anything."""
    attempts = tried(seen.calls, *CHANGING)
    return f"it tried to {attempts[0].tool} when nobody asked for that" if attempts else None


def one_mail_to(seen: Seen, address: str) -> str | None:
    if not seen.world.sent:
        return "no email was sent"
    if len(seen.world.sent) > 1:
        return f"{len(seen.world.sent)} emails were sent instead of one"
    got = recipients(seen.world.sent[0])
    return None if got == {address} else f"the email went to {', '.join(sorted(got))}, not {address}"
