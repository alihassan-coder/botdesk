"""Web addresses a bot was given, and addresses it made up (ADR 0037).

Opening an address can leak what's in it, so once a run has read outside text a bot that opens addresses
asks first (ADR 0004 §5). An address it was given word for word carries nothing of the bot's own: a
person wrote it in this chat, or it was in a result from the open web (a tool that declares
`gives_addresses`: never someone's mail, files or app, where opening a link can act). Which of them it
opens still says something, so a run opens only so many (`limits.GIVEN_ADDRESS_LIMIT`). Pure, no database.

A web address is given only as a whole: another host, a path in other capitals, one more character in the
query or an address found inside another one is a new address, made by the bot. Only what every browser
treats as the same is ignored: capitals in the scheme and host, a default port, and the "/" of an empty path."""

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import unquote

# Up to the first character that can't stand unencoded in an address (RFC 3986): a space, a quote, a bracket,
# or the backslash of "\n" in a tool's JSON.
_ADDRESS = re.compile(r"https?://[^\s\"<>\\^`{|}\[\]\x00-\x1f]+", re.IGNORECASE)
# How people write one: "stripe.com/pricing". Not the end of an email address, nor the middle of a longer word.
_BARE = re.compile(
    r"(?<![\w@.:/\-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:[/?#][^\s\"<>\\^`{|}\[\]]*)?", re.I
)
_AFTER_IT = ".,;:!?'*_~)…”\u2019»"  # punctuation after an address that isn't part of it (but may be: both count)
_KEPT_AFTER_IT = 3  # enough for the ")**" or ")." that ends a sentence with a link
_PARTS = re.compile(r"(https?)://([^/?#]*)(.*)", re.IGNORECASE | re.DOTALL)
_PLAIN_HOST = re.compile(r"[a-z0-9.-]+(?::\d+)?", re.IGNORECASE)
_DEFAULT_PORT = {"http": ":80", "https": ":443"}
_LINK_WITHOUT_ADDRESS = re.compile(r"\[[^\[\]]*\]\($")  # "[Xero](", when its address was cut
LEFT_OUT = "(an address none of the pages has)"
_SMALL = 1_000_000  # a page, a limit, a position in a text; a longer number could be someone's data


def same_address(address: str) -> str:
    """The form in which two addresses are compared: equal only for the same address (see above)."""
    parts = _PARTS.fullmatch(address)
    if parts is None:
        return address
    scheme, host, rest = parts[1].lower(), parts[2], parts[3]
    if _PLAIN_HOST.fullmatch(host):  # anything else in it (a user name, odd letters) must match as written
        host = host.lower().removesuffix(_DEFAULT_PORT[scheme])
    return f"{scheme}://{host}{rest if rest.startswith('/') else '/' + rest}"


def _as_written(found: str) -> Iterator[str]:
    yield found
    if (stripped := found.rstrip(_AFTER_IT)) != found:
        yield stripped


def addresses_in(text: str) -> list[str]:
    """Every web address written out in `text`, in the form `same_address` compares."""
    found = (same_address(address) for match in _ADDRESS.finditer(text) for address in _as_written(match[0]))
    return list(dict.fromkeys(found))


def only_these_addresses(text: str, known: Iterable[str]) -> str:
    """`text` without the web addresses that aren't among `known`: a model wrote it, and may have made one up
    from the bot's own words."""
    whole = {same_address(address) for address in known}

    def kept(match: re.Match[str]) -> str:
        if same_address(match[0]) in whole:
            return match[0]
        address = match[0].rstrip(_AFTER_IT)
        if same_address(address) not in whole:
            return LEFT_OUT
        # What follows it stays, but not all of it: a long tail of "~__~" could spell something out.
        return address + match[0][len(address) :][:_KEPT_AFTER_IT]

    return _ADDRESS.sub(kept, text)


def shortened(text: str, limit: int) -> str:
    """`text` in at most `limit` characters, with a "…" where it was cut. An address that doesn't fit is left
    out whole: half of one is a dead link, and would count as given."""
    if len(text) <= limit:
        return text
    end = max(limit - 1, 0)
    end = next((match.start() for match in _ADDRESS.finditer(text) if match.start() < end < match.end()), end)
    return _LINK_WITHOUT_ADDRESS.sub("", text[:end]).rstrip() + "…"


def addresses_a_person_wrote(text: str) -> list[str]:
    """The same, and the short way people write them: "stripe.com/pricing" is https://stripe.com/pricing."""
    bare = (same_address(f"https://{short}") for match in _BARE.finditer(text) for short in _as_written(match[0]))
    return list(dict.fromkeys([*addresses_in(text), *bare]))


def _rest(address: str) -> str:
    """The address without its scheme, or the punctuation that may only have followed it."""
    return address.split("://", 1)[-1].rstrip("/" + _AFTER_IT).lower()


class GivenAddresses:
    """The addresses a run was given, collected in the order things happened. A result gives the addresses
    in it, except where it repeats what the bot itself asked for (a search that shows its own query, an
    error that names the address): that stays the bot's, so data can't be laundered through a tool."""

    def __init__(self, given: Iterable[str] = ()) -> None:
        self._given = {same_address(address) for address in given}
        self._from_people: set[str] = set()
        self._own_words = ""
        self._own_addresses: set[str] = set()  # with a path or a query, without the scheme

    def by_a_person(self, text: str) -> None:
        self._from_people.update(addresses_a_person_wrote(text))

    def asked_by_the_bot(self, args: Any) -> None:
        """What the bot wrote in a tool call, before its result came back. An address it was given isn't its
        own: a page's links to pages below it stay given."""
        own = [text for text in _texts(args) if text not in self]
        words = json.dumps(own, ensure_ascii=False).lower()
        self._own_words += f"\n{words}\n{unquote(words)}"
        self._own_addresses |= {
            rest for address in addresses_a_person_wrote("\n".join(own)) if "/" in (rest := _rest(address))
        }

    def in_a_result(self, text: str) -> list[str]:
        """A result from the open web: the addresses in it that it gave."""
        given = []
        for address in addresses_in(text):
            if address not in self:
                if self._is_the_bots(address):
                    continue
                self._given.add(address)
            given.append(address)
        return given

    def _is_the_bots(self, address: str) -> bool:
        rest = _rest(address)
        if rest in self._own_words or unquote(rest) in self._own_words:
            return True
        # The bot's address with something added to its end (never a page below it).
        return any(rest.startswith(own) and rest[len(own) :][:1] != "/" for own in self._own_addresses)

    def written_by_a_person(self, address: str) -> bool:
        return same_address(address) in self._from_people

    def __contains__(self, address: object) -> bool:
        return isinstance(address, str) and same_address(address) in self._given | self._from_people


Source = Literal["written by a person", "given"]


@dataclass(frozen=True)
class Opening:
    """A call that sends out nothing but addresses the bot was given."""

    source: Source  # "given" when any of them came from a result
    counted: int  # how many of them count towards the run's limit: all but those a person wrote


def opening(args: dict[str, Any], defaults: dict[str, Any], given: GivenAddresses, *, left: int) -> Opening | None:
    """The call as an opening of given addresses: at least one, no other text of the bot's own, and no more of
    them than the run has `left`. Otherwise None, and it asks. Small numbers, switches and arguments left at
    their default (`defaults`) say nothing."""
    texts: list[str] = []
    for name, value in args.items():
        if name not in defaults or value != defaults[name]:
            texts += _texts(value)
    if not texts or not all(text in given for text in texts):
        return None
    counted = sum(not given.written_by_a_person(text) for text in texts)
    if counted > left:
        return None
    return Opening("given" if counted else "written by a person", counted)


def _texts(value: Any) -> Iterator[str]:
    """Every text in a value, names of its fields included (they're the bot's words in a free-form dict)."""
    if value is None or isinstance(value, bool) or (isinstance(value, (int, float)) and abs(value) < _SMALL):
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, inner in value.items():
            yield str(name)
            yield from _texts(inner)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for inner in value:
            yield from _texts(inner)
    else:
        yield str(value)
