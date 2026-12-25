"""What a GraphQL document changes (ADR 0060), and the ones written to hide it or to take forever."""

import time

import pytest

from src.own_apis.graphql import MAX_TEXT, Unreadable, mutated
from src.own_apis.wording import risk_of


@pytest.mark.parametrize(
    ("document", "fields"),
    [
        ("mutation { orderDelete(id: 7) { id } }", ["orderDelete"]),
        ("mutation{a:orderDelete,b:issueUpdate(id:1){issue{id}}}", ["orderDelete", "issueUpdate"]),
        ("mutation Tidy($in: In = {ids: [1], x: {y: 2}}) @a(b: {c: 1}) { itemsClear(in: $in) }", ["itemsClear"]),
        ('mutation { note(text: "} orderDelete {") }', ["note"]),
        ('mutation { note(text: """ \\""" } orderDelete { """) { orderDelete } }', ["note"]),
        ("mutation { # orderDelete }\n note }", ["note"]),
        ("mutation { orderDelete: note(orderDelete: 1) @orderDelete }", ["note"]),
        ("mutation { ...A } fragment A on M { ...B ...A } fragment B on M { x: orderDelete }", ["orderDelete"]),
        ("mutation { ... on M @b { ... @a(if: true) { ... { orderDelete } } note } }", ["orderDelete", "note"]),
        ('"What it does" query A { a } mutation B { note } query C { orderDelete }', ["note"]),
        ("query mutation { orderDelete }", []),
        ("{ mutation { orderDelete } }", []),
        ("subscription { orderDelete }", []),
        ("\ufeffmutation { on fragment: query mutation }", ["on", "query", "mutation"]),
    ],
)
def test_a_document_says_which_fields_it_changes(document: str, fields: list[str]) -> None:
    assert mutated(document) == fields


@pytest.mark.parametrize(
    "document",
    [
        *(
            "mutation",
            "mutation {",
            "mutation { a",
            "mutation { a(b: 1 }",
            "mutation { }",
            "mutation { a: }",
            "x { a }",
        ),
        *(
            'mutation { a(b: "',
            'mutation { a(b: """x) }',
            "mutation { ...Gone }",
            "mutation { ... on M a }",
            "mutation ~",
        ),
        *("mutation { a\u2028 }", "# \u2028 mutation { a }", "mutation { a " + " " * MAX_TEXT + "}"),
    ],
)
def test_what_cant_be_read_says_so(document: str) -> None:
    with pytest.raises(Unreadable):
        mutated(document)
    if "mutation" in document and "{" in document:
        assert risk_of("/graphql", [], {"query": document}) == "destructive"


@pytest.mark.parametrize(
    ("body", "risk"),
    [
        ({"query": "mutation { orderDelete(id: 7) { id } }"}, "destructive"),
        ({"query": "mutation { refundCreate(id: 7) { id } }"}, "spend"),
        ({"query": "mutation { ok: paymentCreate }"}, "spend"),
        ({"query": "mutation { payV2 }"}, "spend"),
        (
            [{"query": "{ a }"}, {"query": "mutation { a refundCreate }"}, {"query": "mutation { orderDelete }"}],
            "destructive",
        ),
        ({"query": "mutation { issueUpdate(id: 7) { refunds { id } } }"}, "external-send"),
        ({"query": "query OrderRefunds { refunds orderDelete }", "operationName": "OrderRefunds"}, "external-send"),
        ({"query": "mutation Pay { issueUpdate }", "operationName": "Pay"}, "external-send"),
        ({"query": "delete {this} please"}, "external-send"),  # what somebody looks for
        ([{"query": "mutation { a }" + " " * (MAX_TEXT // 2)}] * 2, "destructive"),  # too much of it
    ],
)
def test_a_change_goes_by_the_fields_of_its_mutations(body: object, risk: str) -> None:
    assert risk_of("/graphql", [], body) == risk


@pytest.mark.parametrize(
    "document",
    [
        *("mutation " + "{a" * 49_000, "mutation {" + "a:" * 49_000, "mutation {" + "a@b(c:[[[" * 11_000),
        *("mutation {" + "... on A{" * 11_000, "mutation {" + "...F " * 19_000 + "}", '"' * 99_000 + "mutation {"),
        *('mutation { a(b: """' + '\\"""' * 24_000, 'mutation { a(b: "' + "\\\\" * 49_000, "mutation {" + "#" * 99_000),
        "mutation { ...F0 }" + " ".join(f"fragment F{n} on M {{ ...F{n + 1} ...F0 }}" for n in range(2_000)),
    ],
)
def test_nothing_in_one_makes_it_slow(document: str) -> None:
    started = time.monotonic()
    assert len(document) <= MAX_TEXT
    assert risk_of("/graphql", [], {"query": document}) == "destructive"
    assert time.monotonic() - started < 2
