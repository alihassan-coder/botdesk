"""Reading an API's own description (ADR 0060): JSON and YAML, OpenAPI 3 and Swagger 2, and the ones made to hurt."""

import json
import time
import tracemalloc
from itertools import pairwise
from typing import Any

import pytest

from src.own_apis import plain_yaml
from src.own_apis.description import MAX_OPERATIONS, NotADescription, named_in, read, search

BASE = "https://api.acme.dev/v1"

SHOP: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "Acme shop"},
    "servers": [{"url": "https://api.acme.dev/v1"}],
    "paths": {
        "/orders": {
            "parameters": [{"$ref": "#/components/parameters/Page"}],
            "get": {
                "summary": "List orders",
                "tags": ["Orders"],
                "parameters": [
                    {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["open", "paid"]}},
                    {"name": "X-Shop", "in": "header", "required": True, "schema": {"type": "string"}},
                ],
            },
            "post": {
                "summary": "Create an order",
                "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/NewOrder"}}}},
            },
        },
        "/orders/{orderId}/refund": {
            "post": {
                "operationId": "refundOrder",
                "description": "Gives a customer their money back.",
                "parameters": [{"name": "orderId", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {
                    "content": {
                        "application/x-www-form-urlencoded": {
                            "schema": {"type": "object", "properties": {"amount": {"type": "integer"}}}
                        }
                    }
                },
            }
        },
        "/customers/{id}": {"delete": {"summary": "Forget a customer"}, "x-note": "ignored"},
    },
    "components": {
        "parameters": {"Page": {"name": "page", "in": "query", "schema": {"type": "integer"}, "description": "From 1"}},
        "schemas": {
            "NewOrder": {
                "type": "object",
                "required": ["customer"],
                "properties": {
                    "customer": {"type": "string", "format": "uuid", "description": "Whose it is"},
                    "lines": {"type": "array", "items": {"$ref": "#/components/schemas/Line"}},
                    "parent": {"$ref": "#/components/schemas/NewOrder"},
                },
            },
            "Line": {
                "allOf": [
                    {"type": "object", "properties": {"sku": {"type": "string"}}, "required": ["sku"]},
                    {"properties": {"count": {"type": "integer"}}},
                ]
            },
        },
    },
}


def test_it_becomes_a_short_list_of_what_the_api_can_do() -> None:
    found = read(json.dumps(SHOP).encode(), base=BASE)

    assert found.title == "Acme shop" and found.left_out == 0
    listed, created, refunded, forgotten = found.operations
    assert listed == {
        "method": "GET",
        "path": "/orders",
        "what": "List orders",
        "group": "Orders",
        "query": {"page": "integer: From 1", "status": "string, one of open, paid"},
        "headers": {"X-Shop": "string, required"},
    }
    assert created["body"] == {
        "customer": "string (uuid), required: Whose it is",
        "lines": [{"sku": "string, required", "count": "integer"}],
        "parent": "the same again",
    }
    assert refunded["what"] == "Gives a customer their money back."
    assert refunded["form"] == {"amount": "integer"} and refunded["in_path"] == {"orderId": "integer, required"}
    assert (forgotten["method"], forgotten["path"]) == ("DELETE", "/customers/{id}")


def test_yaml_and_swagger_2_say_the_same() -> None:
    swagger = b"""
swagger: "2.0"
info: {title: Old shop}
basePath: /v1
paths:
  /orders:
    post:
      summary: Create an order
      parameters:
        - {name: order, in: body, schema: {$ref: "#/definitions/Order"}}
    get:
      summary: List orders
      parameters:
        - {name: limit, in: query, type: integer, description: At most}
  /upload:
    post:
      parameters: [{name: note, in: formData, type: string}]
definitions:
  Order: {type: object, properties: {sku: {type: string}}}
"""
    found = read(swagger, base=BASE)

    by_name = {f"{o['method']} {o['path']}": o for o in found.operations}
    assert by_name["POST /orders"]["body"] == {"sku": "string"}
    assert by_name["GET /orders"]["query"] == {"limit": "integer: At most"}
    assert by_name["POST /upload"]["form"] == {"note": "string"}


@pytest.mark.parametrize(
    ("server", "described", "base", "path"),
    [
        ("https://api.acme.dev/v1", "/orders", "https://api.acme.dev/v1", "/orders"),
        ("/v1", "/orders", "https://api.acme.dev", "/v1/orders"),  # the address given is the host alone
        (None, "/v1/orders", "https://api.acme.dev/v1", "/orders"),  # the description counts from the host
        ("https://{region}.acme.dev/api", "/orders", "https://eu.acme.dev/other", "/orders"),
    ],
)
def test_paths_are_as_a_call_gives_them(server: str | None, described: str, base: str, path: str) -> None:
    document: dict[str, Any] = {"openapi": "3.0.0", "paths": {described: {"get": {"summary": "List"}}}}
    if server:
        document["servers"] = [{"url": server}]
    assert read(json.dumps(document).encode(), base=base).operations[0]["path"] == path


def test_the_server_that_counts_is_the_one_at_the_address() -> None:
    upload = {"post": {"summary": "Upload", "servers": [{"url": "https://files.acme.dev"}]}}
    old = {"get": {"summary": "Old"}, "servers": [{"url": "https://api.acme.dev/v0"}]}
    document: dict[str, Any] = {
        "openapi": "3.1.0",
        "servers": [{"url": "https://sandbox.acme.dev/beta"}, {"url": "https://api.acme.dev/v1"}, {"url": 3}],
        "paths": {"/orders": {"get": {"summary": "List"}}, "/files": upload, "/old": old},
    }
    here = read(json.dumps(document).encode(), base="https://api.acme.dev")
    assert [operation["path"] for operation in here.operations] == ["/v1/orders", "/v0/old"]
    assert here.left_out == 1  # at another address, which bots don't reach
    # When none of them is the address given, they say nothing about it.
    elsewhere = read(json.dumps(document).encode(), base="https://acme.example/api")
    assert [operation["path"] for operation in elsewhere.operations] == ["/orders", "/files", "/old"]


def test_a_bot_finds_what_it_needs() -> None:
    operations = read(json.dumps(SHOP).encode(), base=BASE).operations

    assert search(operations, "give a customer a refund", limit=1)[0]["path"] == "/orders/{orderId}/refund"
    assert search(operations, "list the open orders", limit=1)[0]["method"] == "GET"
    assert search(operations, "POST /orders", limit=5) == [operations[1]]
    assert search(operations, "post /orders/42/refund", limit=5) == [operations[2]]
    assert search(operations, "weather", limit=5) == []
    users = [{"method": "GET", "path": path, "what": ""} for path in ("/users/{id}", "/users/me")]
    assert search(users, "GET /users/me", limit=5) == [users[1]]
    assert search(users, "GET /users/7", limit=5) == [users[0]]


@pytest.mark.parametrize(
    "content",
    [
        *(b"", b"[]", b"{", b'"hello"', b"<html>Docs</html>", b"\x00\x01\x02", b"{: : [", b'{"openapi": "3.0.0"}'),
        *(b'{"openapi": "3.0.0", "paths": {}}', b'{"openapi": "3.0.0", "paths": []}', b"[" * 200_000),
        b'{"swagger": "2.0", "paths": {"/a": 1, "/b": {"get": 2}, "c": {"get": {}}}}',
    ],
)
def test_anything_else_isnt_a_description(content: bytes) -> None:
    with pytest.raises(NotADescription):
        read(content, base=BASE)


def test_what_should_be_words_and_isnt_says_nothing() -> None:
    odd = {
        "openapi": 3,
        "info": [],
        "servers": {"url": 1},
        "paths": {
            "/a": {
                "parameters": "x",
                "get": {
                    "summary": {"a": 1},
                    "description": ["b"],
                    "tags": [{"c": 1}],
                    "parameters": [1, None, {"name": ["n"], "in": "query"}, {"name": "ok", "in": "query", "schema": 4}],
                    "requestBody": {"content": {"application/json": {"schema": {"type": ["string", {"x": 1}]}}}},
                },
            }
        },
    }
    operation = read(json.dumps(odd).encode(), base=BASE).operations[0]
    assert (operation["what"], operation["path"], operation["query"]) == ("", "/a", {"ok": "value"})


def _quickly(document: Any, *, seconds: float = 10) -> list[dict[str, Any]]:
    content = document if isinstance(document, bytes) else json.dumps(document).encode()
    started = time.monotonic()
    operations = read(content, base=BASE).operations
    assert time.monotonic() - started < seconds
    return operations


def test_a_description_made_to_never_end_does() -> None:
    # Each schema is twenty of the next one: 20 to the power of 20 when followed to the end.
    schemas = {f"S{i}": {"allOf": [{"$ref": f"#/components/schemas/S{i + 1}"}] * 20} for i in range(30)}
    fields = {
        f"F{i}": {"properties": {f"a{n}": {"$ref": f"#/components/schemas/F{i + 1}"} for n in range(50)}}
        for i in range(9)
    }
    body = {
        name: {"requestBody": {"content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}"}}}}}
        for name in ("S0", "F0")
    }
    paths = {f"/{name}/{n}": {"post": body[name]} for name in body for n in range(200)}
    operations = _quickly({"openapi": "3.0.0", "paths": paths, "components": {"schemas": {**schemas, **fields}}})
    assert len(operations) == 400 and max(len(json.dumps(operation)) for operation in operations) < 10_000

    ring = {"A": {"$ref": "#/components/schemas/B"}, "B": {"$ref": "#/components/schemas/A"}}
    paths = {"/a": {"post": {"requestBody": {"content": {"application/json": {"schema": ring["A"]}}}}}}
    assert _quickly({"openapi": "3.0.0", "paths": paths, "components": {"schemas": ring}})[0]["body"] == "value"


def _small(document: Any) -> bytes:
    content = json.dumps(document, separators=(",", ":")).encode()
    assert len(content) < 200_000
    return content


def test_a_small_one_that_points_at_long_lists_again_and_again() -> None:
    """Parameters, kinds of body and required fields: each list long, and used by every operation."""
    many = 10_000
    text = {"properties": {"a": {"type": "string"}}, "required": ["a"] * many}
    shared = {
        "x": {"parameters": [{}] * many, "get": {}},
        "kinds": {"content": {f"{n:x}": 0 for n in range(many // 4)}},
        "text": text,
        "twenty": {"properties": {f"p{n}": {"properties": {"z": {"$ref": "#/text"}}} for n in range(100)}},
        "far": {"$ref": "#/" + "a/" * 5000},
    }
    body = {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/twenty"}}}}}
    paths: dict[str, Any] = {f"/{n}": {"$ref": "#/x"} for n in range(500)}
    paths |= {f"/k{n}": {"post": {"requestBody": {"$ref": "#/kinds"}}} for n in range(300)}
    paths |= {f"/t{n}": {"post": body} for n in range(300)}
    paths |= {f"/f{n}": {"$ref": "#/far"} for n in range(300)}
    content = _small({"openapi": "3.0.0", **shared, "paths": paths})
    assert len(_quickly(content)) == 1100


def test_a_small_one_doesnt_grow_in_memory() -> None:
    names = ["m0", "m1", "m2", "m3"]
    parts: dict[str, Any] = {"m0": {"required": ["a"] * 10_000, "properties": {"a": {"type": "string"}}}}
    parts |= {name: {"allOf": [{"$ref": f"#/{before}"}] * 20} for before, name in pairwise(names)}
    body = {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/m3"}}}}}
    content = _small({"openapi": "3.0.0", **parts, "paths": {"/a": {"post": body}}})
    tracemalloc.start()
    try:
        assert list(_quickly(content)[0]["body"]) == ["a"]
        assert tracemalloc.get_traced_memory()[1] < 20_000_000
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("yaml", [False, True])
def test_it_stops_by_itself_when_the_time_is_up(yaml: bool) -> None:
    """Nobody can stop a thread from outside."""
    lines = [f"  /{n}: {{get: {{summary: List}}}}" for n in range(20_000)]
    paths = {f"/{n}": {"get": {"summary": "List"}} for n in range(20_000)}
    content = "\n".join(["openapi: 3.0.0", "paths:", *lines]) if yaml else json.dumps({"openapi": "3", "paths": paths})
    started = time.monotonic()
    with pytest.raises(NotADescription, match="too long"):
        read(content.encode(), base=BASE, until=started)
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("looks", [2, 5, 9])
def test_yaml_looks_at_the_time_while_it_builds_what_it_read_too(looks: int) -> None:
    """Five looks while it goes through the parts, four while it puts them together, four while it fills them in."""
    seen = 0

    def still() -> None:
        nonlocal seen
        seen += 1
        if seen > looks:
            raise TimeoutError

    parts = 4 * plain_yaml.EVERY
    with pytest.raises(TimeoutError):
        plain_yaml.load(b"[" + b"a," * parts + b"]", still=still)
    assert seen == looks + 1


def test_yaml_that_holds_itself_or_grows_without_end() -> None:
    itself = b"""
openapi: 3.0.0
paths:
  /a:
    post:
      requestBody: {content: {application/json: {schema: &s {type: array, items: *s}}}}
"""
    assert _quickly(itself)[0]["body"]
    lines = [b"a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [b"a%d: &a%d [%s]" % (i, i, b", ".join([b"*a%d" % (i - 1)] * 10)) for i in range(1, 12)]
    lines += [b"openapi: 3.0.0", b"paths: {/a: {get: {summary: *a11, parameters: [{name: q, in: query, enum: *a11}]}}}"]
    assert _quickly(b"\n".join(lines))[0]["path"] == "/a"


@pytest.mark.parametrize(
    "schema",
    [
        b"[" * 200_000 + b"]" * 200_000,
        b"{a: " * 5000 + b"1" + b"}" * 5000,
        b"!!int '" + b":".join([b"1"] * 300_000) + b"'",
        b"!!python/object/apply:os.getcwd []",
        b"[" + b"a," * 600_000 + b"]",
    ],
)
def test_yaml_made_to_stop_the_server_is_turned_down(schema: bytes) -> None:
    started = time.monotonic()
    with pytest.raises(NotADescription):
        read(b"openapi: 3.0.0\npaths: {/a: {get: {}}}\nx: " + schema, base=BASE)
    assert time.monotonic() - started < 10


def test_merges_are_followed_and_counted() -> None:
    shared = b"""
openapi: 3.0.0
x-list: &list {tags: [Lists], summary: List things}
x-more: &more {summary: Not this one, description: A longer word on it}
paths:
  /a: {get: {<<: [*list, *more], summary: List a}}
  /b: {get: {<<: *list}}
"""
    assert [(o["path"], o["what"], o["group"]) for o in _quickly(shared)] == [
        ("/a", "List a", "Lists"),
        ("/b", "List things", "Lists"),
    ]
    itself = b"openapi: 3.0.0\npaths: &p {<<: *p, /a: {get: {summary: List a}}}"
    assert _quickly(itself)[0]["path"] == "/a"
    fields = b", ".join(b"k%d: 1" % n for n in range(10))
    lines = [b"m0: &m0 {%s}" % fields]
    lines += [b"m%d: &m%d {<<: [%s]}" % (i, i, b", ".join([b"*m%d" % (i - 1)] * 10)) for i in range(1, 10)]
    with pytest.raises(NotADescription):
        _quickly(b"\n".join([*lines, b"openapi: 3.0.0", b"paths: {/a: {get: {}}}"]))


def test_a_number_without_end_stays_text() -> None:
    long = b":".join([b"1"] * 300_000)
    assert _quickly(b"openapi: 3.0.0\nx: " + long + b"\npaths: {/a: {get: {summary: List a}}}")[0]["what"] == "List a"


def test_a_huge_one_is_cut_and_says_so() -> None:
    paths = {f"/things/{n}": {"get": {"summary": f"Thing {n}", "description": "d" * 4000}} for n in range(2500)}
    found = read(json.dumps({"openapi": "3.0.0", "paths": paths}).encode(), base=BASE)
    assert len(found.operations) == MAX_OPERATIONS and found.left_out == 1000
    assert max(len(json.dumps(operation)) for operation in found.operations) < 2000


def test_a_page_names_its_description() -> None:
    page = """<script>SwaggerUIBundle({url: "/static/logo.json", urls: ['./openapi.yaml'], x: "a.css"})</script>"""
    assert named_in(page) == ["./openapi.yaml"]
    assert named_in("<html>nothing</html>") == []
