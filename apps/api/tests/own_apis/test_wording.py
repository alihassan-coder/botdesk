"""What a request to an own API says it does (ADR 0060): what `read` opens by itself, and which changes ask like a
deletion or a payment. Tables of words."""

from typing import Any

import pytest

from src.own_apis.wording import acting, acting_value, listed_to_read, risk_of

READS = [
    *("/orders", "/orders/7", "/order/7", "/posts/3", "/post/3", "/archive", "/addresses", "/settings", "/newsletter"),
    *("/refunds", "/payments", "/me", "/users.list", "/books", "/runs/9/steps", "/creatives", "/updates", "/sets"),
    *(
        "/v1/checkout",
        "/2.0/order/12",
        "/2026-01/order",
        "/captures/7",
        "/orders/canceled",
        "/orders/deleted",
    ),
    *("/a;b=1/c", "/orders/updated_since", "/payments/7/cancellations"),
    # Names of things and people that begin with a verb.
    *("/PayRuns", "/plans/p1/add_ons", "/users/mark"),
    *("/projects/7/merge_requests", "/order-items", "/orderItems", "/release-notes", "/blog/how-to-delete-a-user"),
    # Ids nobody wrote, where letters only look like a word.
    *("/orders/3add4b5c-0000-4add-9000-aaaaaaaaaaaa", "/files/dQw4w9WgXcQ", "/customers/cus_Nf3add9", "/items/3add9"),
    *("/commits/add9f3e", "/x/V1StGXR8_Z5jdHi6B-myT", "/rec/kJhGfAdd", "/ids/01ARZ3NDEKTSV4RRFFQ69G5FAV"),
]
ACTS = [
    *("/bot/sendMessage", "/bot/sendmessage", "/users/3/delete", "/chat.postMessage", "/orders/7:cancel"),
    *("/orders/7/refund-now", "/create_order", "/channels.archive", "/deleteUser", "/subscribe", "/orders/7/approve"),
    *("/%64elete", "/%2564elete", "/orders/batch-delete", "/orders/7/do_cancel", "/orders/7/mark-as-paid", "/logOut"),
    *("/orders/7;delete", "/orders/7/void", "/orders/7/capture", "/forwardMessage", "/banChatMember", "/addUser"),
    *("/deleteorder/7", "/orderdelete/7", "/orders/7/refund", "/orders/7/return", "/orders/7/pay", "/payInvoice"),
    *("/sendSMSv2", "/batch_delete_v2", "/deleteV2order", "/cart/add", "/notifications/mark-all-read", "/trash/empty"),
    # Whatever counts as a deletion in a change.
    *("/drop-user-7", "/drop-table-users", "/new-user-delete", "/rm/7", "/del_user/7", "/trash", "/messages/discard"),
    *("/users/7/deletion", "/disks/7/wipe", "/apps/uninstall-7"),
    # Only the app's own description says that this is a product.
    *("/products/drop-shoulder-tee", "/repos/btford/write-good"),
]


@pytest.mark.parametrize("path", READS)
def test_reading_opens_what_names_a_thing(path: str) -> None:
    assert acting(path) is None


@pytest.mark.parametrize("path", ACTS)
def test_reading_opens_nothing_that_says_it_acts(path: str) -> None:
    assert acting(path)


@pytest.mark.parametrize(
    ("name", "value", "acts"),
    [
        ("action", "delete_order", True),
        ("action", "deleteorder", True),
        ("mode", "delete", True),
        ("action", "del", True),
        ("op", "rm", True),
        ("actions[]", "remove", True),
        ("method", "flickr.photos.delete", True),
        ("Method", "POST", True),
        ("cmd", "archive", True),
        ("op", "bulk_post", True),
        ("method", "flickr.photos.search", False),
        ("action", "query", False),
        ("mode", "share", False),
        ("status", "cancel", False),  # what to look for, not what to do
    ],
)
def test_a_query_can_say_what_to_do_too(name: str, value: str, acts: bool) -> None:
    assert (acting_value([("page", "1"), (name, value)]) is not None) is acts


def listed(method: str, path: str, what: str) -> dict[str, Any]:
    return {"method": method, "path": path, "what": what}


DESCRIBED = [
    listed("GET", "/orders/{id}", "One order"),
    listed("POST", "/orders/delete", "Delete orders"),
    listed("GET", "/orders/{id}/refund", "Get the refund of an order"),
    listed("GET", "/orders/{id}/return", "Return an order"),
    listed("GET", "/orders/{id}/close", "closeOrder"),
    listed("GET", "/products/{handle}", "Shows a product"),
    listed("GET", "/users/{id}/delete", "Get rid of a user"),
    listed("GET", "/labels/{id}/call", "Starts a call"),
    listed("GET", "/labels/{id}/order", "Lists what is in it"),
    listed("GET", "/apply/{form}", "deleteEverything"),
    listed("GET", "/items/{id}", "One item"),
    listed("GET", "/items/{id}/{action}", "One thing about an item"),
    listed("GET", "/repos/{owner}/{repo}", "Get a repository"),
    listed("GET", "/trash", "What was thrown away"),
    listed("GET", "/messages/{id}/trash", "Trash a message"),
    listed("GET", "/{slug}", "A page"),
]


@pytest.mark.parametrize(
    ("path", "reads"),
    [
        ("/orders/7/refund", True),
        ("/labels/7/order", True),
        ("/products/clear-phone-case", True),
        ("/products/save-the-date-card", True),
        ("/products/drop-shoulder-tee", True),
        ("/products/new-balance-574", True),
        ("/repos/btford/write-good", True),
        ("/trash", True),
        ("/messages/7/trash", False),
        ("/items/7/charge", False),  # `{action}` says what to do
        ("/items/7/start", False),
        ("/items/7/delete", False),
        ("/items/send-email", False),  # hardly an id
        ("/products/drop-user-7", False),
        ("/products/drop-table-users", False),
        ("/products/new-user-delete", False),
        ("/products/rm-7", False),
        ("/repos/btford/deleteRepo", False),
        ("/repos/btford/sendEmailNow", False),
        ("/drop-table-users", False),  # nothing before it says that it's a page
        ("/products/%63lear-phone-case", True),
        ("/orders/7/return", False),  # it says itself that it acts
        ("/orders/7/close", False),
        ("/labels/7/call", False),
        ("/users/7/delete", False),
        ("/apply/x", False),
        ("/orders/delete", False),  # another address, which takes a POST
        ("/products/delete", False),  # more likely one nobody described than a product called that
        ("/products/batch-delete", False),
        ("/products/deleteorder", False),
        ("/orders/7/cancel", False),  # not listed
        ("/orders/7%3Fx/cancel", False),
        ("/", False),
    ],
)
def test_what_the_apps_own_description_lists_as_reading_is_opened(path: str, reads: bool) -> None:
    assert listed_to_read(DESCRIBED, path) is reads
    assert not listed_to_read([], path)


def risk(path: str, body: Any = None, base: str = "/v1", **query: str) -> str:
    return risk_of(path, list(query.items()), body, base=base)


@pytest.mark.parametrize(
    "path",
    ["/orders/7/delete", "/deleteorder/7", "/orders/bulk-delete-old", "/%64elete", "/users/7/deletion", "/bin/empty"],
)
def test_a_change_that_deletes_counts_as_a_deletion(path: str) -> None:
    assert risk(path) == "destructive"


@pytest.mark.parametrize(
    "body",
    [
        *({"action": "delete_order"}, {"op": "remove"}, {"method": "DELETE"}, {"http_method": "DELETE"}),
        *({"httpMethod": "delete"}, {"mode": "purge"}, {"method": "users.delete"}, {"command": "DROP TABLE orders"}),
        *([{"op": "remove", "path": "/name"}], {"requests": [{"id": 1}, {"method": ["DELETE"], "url": "/orders/7"}]}),
        {"action": "delete", "then": "refund"},
        *({"operationName": "deleteOrder"}, {"actions": ["delete"]}, {"action": {"type": "delete"}}),
        *({"operations": [{"kind": "remove", "id": 7}]}, {"requests": [{"url": "/orders/7/delete"}]}),
        *({"batch": [{"method": "POST", "relative_url": "orders/7/delete"}]}, {"paths": ["/orders/7/%64elete"]}),
        *([{"path": "/api?action=delete"}], {"request": {"method": "POST", "uri": "https://api.acme.dev/users/rm"}}),
        [{"op": "copy", "path": "/orders/7/delete"}],  # no JSON Patch: it says neither what nor from where
    ],
)
def test_a_change_can_say_in_a_value_that_it_deletes(body: Any) -> None:
    assert risk("/api", body) == "destructive"
    if isinstance(body, dict) and all(isinstance(value, str) for value in body.values()):
        assert risk("/api", **body) == "destructive"
        assert risk_of("/api", [(f"data[{name}]", value) for name, value in body.items()]) == "destructive"


@pytest.mark.parametrize(
    "path",
    [
        *(
            "/refunds",
            "/payments",
            "/payments/7",
            "/payouts",
            "/transfers",
            "/charges",
            "/PayRuns",
            "/orders/7/capture",
        ),
        *("/invoices/7/pay", "/payInvoice", "/payinvoice", "/createpayment", "/refundorder/7", "/checkout/sessions"),
        *("/payment_intents/pi_3Nf2/confirm", "/transfers/7/complete", "/customers/7/payments", "/charge"),
    ],
)
def test_a_change_that_moves_money_counts_as_spending(path: str) -> None:
    assert risk(path) == "spend"


def test_money_in_a_value_or_in_the_apps_own_address() -> None:
    assert risk("/api", {"action": "refund"}) == risk("/api", method="createCharge") == "spend"
    assert risk("/", base="/v2/payments") == risk("/7/execute", base="/v2/payments") == "spend"
    assert risk("/refunds", {"action": "delete"}) == "destructive"  # the stricter of the two
    for url in ("/refunds", "https://api.acme.dev/v1/refunds", "/orders/7/refund"):
        assert risk("/batch", {"requests": [{"method": "GET", "url": "/orders"}, {"method": "POST", "url": url}]})
        assert risk("/batch", {"requests": [{"method": "POST", "url": url}]}) == "spend"
    assert risk_of("/batch", [("requests[0][method]", "POST"), ("requests[0][url]", "/refunds")]) == "spend"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/orders", {"payment_method": "transfer", "note": "delete it and refund me"}),
        ("/payments/7/notes", None),  # a note, not money
        ("/todos", {"task": "Delete the old logo"}),  # what somebody wrote
        ("/orders/7/cancel", None),
        ("/chargers/7/start", None),
        ("/discharge", None),
        ("/customers/cus_Nf3del9", None),
        ("/orders", [1, None, True, {"count": 3}]),
        ("/batch", {"requests": [{"method": "GET", "url": "/refunds"}]}),
        ("/orders/7", [{"op": "replace", "path": "/payment/note", "value": "x"}]),  # a place in the order
        ("/products", {"images": [{"url": "https://cdn.acme.dev/clear-case.jpg?v=2"}]}),
        ("/webhooks", {"url": "https://acme.dev/hooks/refund", "topic": "orders"}),
        ("/todos", {"tasks": [{"title": "Delete"}], "action": {"note": "then delete the old one"}}),
    ],
)
def test_any_other_change_is_what_it_was(path: str, body: Any) -> None:
    assert risk(path, body) == "external-send"
