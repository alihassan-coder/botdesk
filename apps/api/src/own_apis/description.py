"""An API's own description, OpenAPI 3 or Swagger 2 (ADR 0060): read once into a short list of what the API can do,
which a bot searches with `look_up`. It's outside text: it only ever reaches a model as a tool's answer.

    found = read(content, base="https://api.acme.dev/v1")   # Description, or NotADescription
    search(found.operations, "refund an order")
"""

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Any
from urllib.parse import SplitResult, urlsplit

import yaml

from src.own_apis import plain_yaml
from src.own_apis.address import MAX_ADDRESS
from src.runtime.tool_search import rank, words

MAX_JSON = 12 * 1024 * 1024  # GitHub's is 9 MB, Stripe's 7
MAX_YAML = 2 * 1024 * 1024  # reading YAML takes ten times as long
MAX_OPERATIONS = 1500
MAX_PATH = 500
MAX_KEPT = 3 * 1024 * 1024  # of everything together, as JSON
MAX_DETAIL = 6000  # characters of one operation's parameters and body
MAX_FIELDS = 120  # in one operation, nested ones included
MAX_DEPTH = 4
MAX_LISTED = 200  # of one list: parameters, required fields, kinds of body, servers
MAX_REF = 500  # characters
MAX_LOOKS = 1500  # parameters and schemas one operation may look into, and
MAX_LOOKS_IN_ALL = 150_000  # all of them together: a description can name the same thing a million times over
READ_SECONDS = 20.0
SHORT = 200
METHODS = ("get", "post", "put", "patch", "delete")
_NAME_WEIGHT = 3
_AGAIN = "the same again"
_UNSEEN = "not looked into"
_TOO_SLOW = "That description takes too long to read."
_USED = ("type", "format", "enum", "description", "items", "properties", "required")  # of a schema
_PAGE_NAMES_IT = re.compile(r"""["'(]([^"'()\s]{1,300}?\.(?:json|ya?ml))["')]""")

Operation = dict[str, Any]
"""{"method", "path", "what", "group"?, "query"?, "in_path"?, "headers"?, "body"?, "form"?}"""


class NotADescription(ValueError):
    """The message says what it was instead, for the admin."""


@dataclass(frozen=True)
class Description:
    title: str
    operations: list[Operation]
    left_out: int  # operations beyond what is kept


def read(content: bytes, *, base: str, until: float | None = None) -> Description:
    """Every operation, with paths as a call gives them (behind `base`). Takes a while for a big one: not in the
    event loop. `until` (`time.monotonic()`): it gives up then, by itself, because nobody can stop a thread."""
    until = time.monotonic() + READ_SECONDS if until is None else until
    document = _loaded(content, until)
    paths = document.get("paths")
    if not ("openapi" in document or "swagger" in document) or not isinstance(paths, Mapping):
        raise NotADescription("It isn't an OpenAPI description.")
    reader = _Reader(document, until)
    here = _path_of(base)
    home = _at_home(document.get("servers"), base)
    own = _first_base(document) if home is None else home
    operations: list[Operation] = []
    left_out = size = 0
    for path, item in paths.items():
        if not isinstance(path, str) or not path.startswith("/") or not isinstance(item, Mapping):
            continue
        item = reader.at(item)
        for method in METHODS:
            found = item.get(method)
            if not isinstance(found, Mapping):
                continue
            there: str | None = own
            if servers := found.get("servers") or item.get("servers"):
                there = _at_home(servers, base)
            if there is None and home is None:
                there = own  # none of its servers is the address given, so they say nothing about it
            if there is None or len(operations) >= MAX_OPERATIONS or size > MAX_KEPT:
                left_out += 1  # too many, or at another address, which bots don't reach
                continue
            operation = reader.operation(method, _behind(there, here, path[:MAX_PATH]), found, item.get("parameters"))
            size += len(json.dumps(operation))
            operations.append(operation)
    if not operations:
        raise NotADescription("That description lists nothing the API can do.")
    info = document.get("info")
    title = info.get("title") if isinstance(info, Mapping) else None
    return Description(_short(title, 120), operations, left_out)


def named_in(page: str) -> list[str]:
    """Addresses of a description that a documentation page (Swagger UI, Redoc…) names, the likeliest first."""
    found = dict.fromkeys(_PAGE_NAMES_IT.findall(page))
    likely = [name for name in found if re.search(r"openapi|swagger|api-docs|spec", name, re.I)]
    return likely[:3]


def search(operations: Sequence[Operation], query: str, *, limit: int) -> list[Operation]:
    """Those that match best. `POST /orders` finds exactly that one."""
    method, _, path = query.strip().partition(" ")
    if method.lower() in METHODS and path.startswith("/"):
        exact = [o for o in operations if o["method"] == method.upper() and same_path(o["path"], path.strip())]
        if exact:  # `/users/me` rather than `/users/{id}`
            return [min(exact, key=lambda operation: operation["path"].count("{"))]
    texts = [_words_of(operation) for operation in operations]
    return [operations[position] for position in rank(texts, query, limit=limit)]


def same_path(described: str, asked: str) -> bool:
    """`/orders/{id}` is `/orders/42` and `/orders/{orderId}` too."""
    one, other = described.strip("/").split("/"), asked.partition("?")[0].strip("/").split("/")
    return len(one) == len(other) and all(
        a == b or (a.startswith("{") and a.endswith("}")) for a, b in zip(one, other, strict=True)
    )


def _words_of(operation: Operation) -> list[str]:
    path = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", operation["path"])
    name = words(f"{path} {operation['what']} {operation.get('group', '')}")
    rest = json.dumps([operation.get(part) for part in ("query", "body", "form")])
    return name * _NAME_WEIGHT + words(f"{operation['method']} {rest[:2000]}")


def _still(until: float) -> None:
    if time.monotonic() > until:
        raise NotADescription(_TOO_SLOW)


def _loaded(content: bytes, until: float) -> Mapping[str, Any]:
    start = content[:200].lstrip(b"\xef\xbb\xbf \t\r\n")
    try:
        if start.startswith(b"{"):
            if len(content) > MAX_JSON:
                raise NotADescription(f"That description is larger than {MAX_JSON // 1024 // 1024} MB.")
            document = json.loads(content)
        elif start.startswith(b"<"):
            raise NotADescription("It's a page, not an OpenAPI description.")
        else:
            if len(content) > MAX_YAML:
                raise NotADescription(
                    f"That description is larger than {MAX_YAML // 1024 // 1024} MB. Link its JSON form if it has one."
                )
            document = plain_yaml.load(content, still=lambda: _still(until))
    except NotADescription:
        raise
    except (ValueError, yaml.YAMLError, RecursionError) as error:
        raise NotADescription("It can't be read as JSON or YAML.") from error
    if not isinstance(document, Mapping):
        raise NotADescription("It isn't an OpenAPI description.")
    return document


def _first_base(document: Mapping[str, Any]) -> str:
    """The path the description's own paths stand behind (`/v1`)."""
    servers = document.get("servers")
    first = servers[0] if isinstance(servers, list) and servers else None
    url = first.get("url") if isinstance(first, Mapping) else document.get("basePath")
    return _path_of(url)


def _at_home(servers: Any, base: str) -> str | None:
    """The path of the one of `servers` that `base` is at: the same host, and the longest path that leads there. None
    when it's none of them."""
    home, here = _split(base).hostname, _path_of(base)
    paths = []
    for server in servers[:MAX_LISTED] if isinstance(servers, list) else []:
        url = server.get("url") if isinstance(server, Mapping) else None
        if isinstance(url, str) and _split(url).hostname in (None, home):  # None: just a path
            paths.append(_path_of(url))
    return max(paths, key=lambda path: len(path) if (here + "/").startswith(path + "/") else -1, default=None)


def _split(url: Any) -> SplitResult:
    """The parts of an address; of anything else, nothing."""
    try:
        parts = urlsplit(url[:MAX_ADDRESS] if isinstance(url, str) else "")
        _ = parts.hostname  # raises too
        return parts
    except ValueError:
        return urlsplit("")


def _path_of(url: Any) -> str:
    return _split(url).path.rstrip("/")


def _behind(own: str, here: str, path: str) -> str:
    """A described path as a call gives it, behind the address an admin gave: `/v1/orders` is `/orders` at
    `https://…/v1`, wherever the description counts from."""
    whole = own + path
    return whole[len(here) :] if whole.startswith(here + "/") else path


def _short(value: Any, most: int = SHORT) -> str:
    """A line of text or a number. Anything else says nothing: written out it could be endless."""
    if not isinstance(value, str | int | float):
        return ""
    text = " ".join(str(value)[: most * 4].split())
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


class _Reader:
    """Shortens one document's operations. `$ref`s are followed inside the document only, and not in circles. A small
    document can point at the same thing without end, so everything it goes through is cut, counted and timed."""

    def __init__(self, document: Mapping[str, Any], until: float) -> None:
        self._document = document
        self._until = until
        self._left = 0  # fields this operation may still list
        self._looks = 0  # schemas it may still look into
        self._looks_in_all = MAX_LOOKS_IN_ALL

    def at(self, value: Any, seen: tuple[str, ...] = ()) -> Mapping[str, Any]:
        """What `value` is or points to; empty when that's nowhere here."""
        _still(self._until)
        while isinstance(value, Mapping) and isinstance(ref := value.get("$ref"), str):
            if ref in seen or not ref.startswith("#/") or len(seen) > 20 or len(ref) > MAX_REF:
                return {}
            seen = (*seen, ref)
            found: Any = self._document
            for step in ref[2:].split("/"):
                step = step.replace("~1", "/").replace("~0", "~")
                found = found.get(step) if isinstance(found, Mapping) else None
            value = found
        return value if isinstance(value, Mapping) else {}

    def operation(self, method: str, path: str, found: Mapping[str, Any], shared: Any) -> Operation:
        self._left = MAX_FIELDS
        self._looks_in_all -= MAX_LOOKS - self._looks
        self._looks = MAX_LOOKS if self._looks_in_all > 0 else 0
        what = _short(found.get("summary") or found.get("description") or found.get("operationId"))
        more = _short(found.get("description"), 600) if found.get("summary") else ""
        out: Operation = {"method": method.upper(), "path": path, "what": what}
        if more and more != what:
            out["about"] = more
        tags = found.get("tags")
        if isinstance(tags, list) and tags:
            out["group"] = _short(tags[0], 60)
        detail = self._parameters([*self._list(shared), *self._list(found.get("parameters"))])
        detail |= self._body(found)
        if len(json.dumps(detail)) > MAX_DETAIL:  # names only, rather than half of it
            detail = {part: _names_only(value) for part, value in detail.items()}
        return out | detail

    @staticmethod
    def _list(value: Any) -> list[Any]:
        return value[:MAX_LISTED] if isinstance(value, list) else []

    def _parameters(self, given: list[Any]) -> dict[str, Any]:
        places = {"query": "query", "path": "in_path", "header": "headers", "formData": "form"}
        out: dict[str, Any] = {}
        for each in given:
            self._looks -= 1
            if self._looks < 0:
                break
            parameter = self.at(each)
            place, name = parameter.get("in"), _short(parameter.get("name"), 100)
            if not name:
                continue
            if place == "body":  # Swagger 2
                out["body"] = self._schema(parameter.get("schema"), 0, ())
            elif place in places:
                schema = self.at(parameter.get("schema")) or parameter
                out.setdefault(places[place], {})[name] = self._line(schema, parameter)
        return out

    def _body(self, found: Mapping[str, Any]) -> dict[str, Any]:
        content = self.at(found.get("requestBody")).get("content")
        if not isinstance(content, Mapping):
            return {}
        for kind, media in islice(content.items(), MAX_LISTED):
            if not isinstance(media, Mapping):
                continue
            if "json" in str(kind):
                return {"body": self._schema(media.get("schema"), 0, ())}
            if str(kind).startswith("application/x-www-form-urlencoded"):
                return {"form": self._schema(media.get("schema"), 0, ())}
        return {
            "body": f"It takes {', '.join(str(kind)[:60] for kind in islice(content, 3))}, which BotDesk can't send."
        }

    def _schema(self, schema: Any, depth: int, seen: tuple[str, ...]) -> Any:
        """A schema as a bot reads it: {"field": "type, required: what it is"}, nested where it is."""
        self._looks -= 1
        if self._looks < 0:
            return _UNSEEN
        ref = schema.get("$ref") if isinstance(schema, Mapping) else None
        if isinstance(ref, str):
            if ref in seen:
                return _AGAIN
            seen = (*seen, ref)
        whole = self._merged(self.at(schema), seen)
        fields = whole.get("properties")
        if isinstance(fields, Mapping) and fields:
            if depth >= MAX_DEPTH:
                return "object"
            must = {each for each in self._list(whole.get("required")) if isinstance(each, str)}
            out: dict[str, Any] = {}
            for name, field in fields.items():
                if self._left <= 0:
                    out["…"] = "more fields than fit here"
                    break
                self._left -= 1
                inner = self._schema(field, depth + 1, seen)
                name = _short(name, 100)
                if inner in (_AGAIN, _UNSEEN):
                    out[name] = inner
                elif isinstance(inner, str):
                    out[name] = self._line(self.at(field), {"required": name in must})
                else:
                    out[f"{name} (required)" if name in must else name] = inner
            return out
        if whole.get("type") == "array" or "items" in whole:
            return [self._schema(whole.get("items"), depth + 1, seen)] if depth < MAX_DEPTH else "list"
        return self._line(whole, {})

    def _merged(self, schema: Mapping[str, Any], seen: tuple[str, ...]) -> Mapping[str, Any]:
        """`allOf` together; of `oneOf` and `anyOf` the first, which is one that works."""
        parts = (
            self._list(schema.get("allOf")) or (self._list(schema.get("oneOf")) or self._list(schema.get("anyOf")))[:1]
        )
        self._looks -= 1
        if not parts or len(seen) > 20 or self._looks < 0:
            return schema
        fields: dict[str, Any] = {}
        required: list[Any] = []
        out: dict[str, Any] = {key: schema[key] for key in _USED if key in schema}
        for part in [*parts[:20], {key: value for key, value in schema.items() if key in ("properties", "required")}]:
            ref = part.get("$ref") if isinstance(part, Mapping) else None
            if isinstance(ref, str) and ref in seen:
                continue
            found = self._merged(self.at(part), (*seen, ref) if isinstance(ref, str) else (*seen, ""))
            own = found.get("properties")
            fields |= dict(islice(own.items(), MAX_FIELDS + 1)) if isinstance(own, Mapping) else {}
            required = (required + self._list(found.get("required")))[:MAX_LISTED]
            out = {key: found[key] for key in _USED if key in found} | out
        return out | ({"properties": fields, "required": required} if fields else {})

    def _line(self, schema: Mapping[str, Any], parameter: Mapping[str, Any]) -> str:
        """One value: its type, whether it must be there, what it may be and what it's for."""
        kind = schema.get("type")
        kind = (
            "/".join(_short(each, 20) for each in kind[:5]) if isinstance(kind, list) else _short(kind, 20) or "value"
        )
        if kind == "array":
            of = _short(self.at(schema.get("items")).get("type"), 20)
            kind = f"list of {of}" if of else "list"
        if schema.get("format"):
            kind += f" ({_short(schema['format'], 30)})"
        said = [kind + (", required" if parameter.get("required") is True else "")]
        allowed = schema.get("enum")
        if isinstance(allowed, list) and allowed:
            said.append("one of " + ", ".join(_short(value, 40) for value in allowed[:20]))
        about = _short(parameter.get("description") or schema.get("description"), 160)
        return ": ".join([", ".join(said), about]) if about else ", ".join(said)


def _names_only(value: Any) -> Any:
    if isinstance(value, Mapping):
        return ", ".join(str(name) for name in list(value)[:MAX_FIELDS])[: MAX_DETAIL // 4]
    return value if len(json.dumps(value)) < MAX_DETAIL // 4 else "a list of objects"
