"""What a GraphQL document changes (ADR 0060): the names of the fields its mutations ask for, like `orderDelete`,
whatever the document calls them.

    mutated("mutation { gone: orderDelete(id: 7) { id } }")   # ["orderDelete"]

It knows only as much of the language as that takes, and goes through the text once. A document that isn't complete,
holds something else or is longer than `MAX_TEXT` is `Unreadable`: whoever asks must then expect the worst of it."""

import re
from collections.abc import Sequence

MAX_TEXT = 100_000

# Nothing here backs up (`*+`), so no text makes it slow. A character that fits nowhere ends the reading.
_TOKEN = re.compile(
    r"""(?P<ignored>[ \t\r\n,\ufeff]++|\#[^\r\n\u2028\u2029]*+)"""
    r'''|(?P<text>"""(?:\\"""|(?!""")[\s\S])*+"""|(?!""")"(?:\\.|[^"\\\r\n])*+")'''
    r"""|(?P<number>-?[0-9][\w.+-]*+)"""
    r"""|(?P<rest>[_A-Za-z][_0-9A-Za-z]*+|\.\.\.|[!$&():=@\[\]{|}])"""
)
_OPENS, _CLOSES = frozenset("([{"), frozenset(")]}")
_NAME = re.compile(r"[_A-Za-z]")


class Unreadable(Exception):
    pass


def mutated(text: str) -> list[str]:
    """The fields all its mutations ask for, also through fragments. None in a query."""
    if len(text) > MAX_TEXT:
        raise Unreadable
    try:
        return _mutated(_tokens(text))
    except IndexError:  # it ends too early
        raise Unreadable from None


def _tokens(text: str) -> list[str]:
    """Names, `...` and signs as they are; `"` for a text and `0` for a number."""
    found: list[str] = []
    at = 0
    while at < len(text):
        token = _TOKEN.match(text, at)
        if token is None:
            raise Unreadable
        if token.lastgroup != "ignored":
            found.append({"text": '"', "number": "0"}.get(token.lastgroup or "", token.group()))
        at = token.end()
    return found


def _mutated(tokens: Sequence[str]) -> list[str]:
    fields: list[str] = []
    spread: list[str] = []
    fragments: dict[str, tuple[list[str], list[str]]] = {}
    at = 0
    while at < len(tokens):
        kind = tokens[at]
        if kind == '"':  # what is said about the next one
            at += 1
        elif kind in ("{", "query", "subscription"):
            at = _past(tokens, _braces(tokens, at))
        elif kind == "mutation":
            at = _asked(tokens, _braces(tokens, at + 1), fields, spread)
            if not fields and not spread:
                raise Unreadable
        elif kind == "fragment":
            at = _asked(tokens, _braces(tokens, at + 2), *fragments.setdefault(tokens[at + 1], ([], [])))
        else:
            raise Unreadable
    seen: set[str] = set()
    while spread:
        name = spread.pop()
        if name in seen:
            continue
        seen.add(name)
        if name not in fragments:
            raise Unreadable
        fields += fragments[name][0]
        spread += fragments[name][1]
    return fields


def _asked(tokens: Sequence[str], at: int, fields: list[str], spread: list[str]) -> int:
    """Collects the names in the selection that opens at `at`, not those inside them. Returns where it ends."""
    inside = 1  # `... on Mutation {` opens another one of the same level
    at += 1
    while inside:
        sign = tokens[at]
        at += 1
        if sign == "}":
            inside -= 1
        elif sign == "...":
            named = _is_name(tokens[at]) and tokens[at] != "on"
            if named:
                spread.append(tokens[at])
            at = _past_extras(tokens, at + (1 if named else 2 if tokens[at] == "on" else 0))
            if not named:
                if tokens[at] != "{":
                    raise Unreadable
                inside += 1
                at += 1
        elif _is_name(sign):
            if tokens[at] == ":":  # the name before it is only what the answer calls it
                sign, at = tokens[at + 1], at + 2
                if not _is_name(sign):
                    raise Unreadable
            fields.append(sign)
            at = _past_extras(tokens, at)
            if tokens[at] == "{":
                at = _past(tokens, at)
        else:
            raise Unreadable
    return at


def _past_extras(tokens: Sequence[str], at: int) -> int:
    """Past `(id: 7) @include(if: $yes)`."""
    while tokens[at] in ("(", "@"):
        at = _past(tokens, at) if tokens[at] == "(" else at + 2
    return at


def _braces(tokens: Sequence[str], at: int) -> int:
    """The next `{` that isn't inside brackets: a variable's default can hold one."""
    while tokens[at] != "{":
        at = _past(tokens, at) if tokens[at] in _OPENS else at + 1
    return at


def _past(tokens: Sequence[str], at: int) -> int:
    """Behind the bracket that closes the one at `at`."""
    inside = 0
    while True:
        inside += (tokens[at] in _OPENS) - (tokens[at] in _CLOSES)
        at += 1
        if inside == 0:
            return at


def _is_name(token: str) -> bool:
    return bool(_NAME.match(token))
