"""Where a bot's call to an own API may go, and that nobody sees its key (ADR 0060). Tables of tricks."""

import base64
import json

import pytest

from src.own_apis.address import BadAddress, base_address, checked_headers, key_header, refuse_acting, target
from src.own_apis.key import Key, opened, sealed

BASE = "https://api.acme.dev/v1"
SECRET = "test-shop+key/not-real=1234"


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (" https://api.acme.dev/v1/ ", BASE),
        ("https://API.acme.dev", "https://api.acme.dev"),
        ("https://api.acme.dev:8443/rest", "https://api.acme.dev:8443/rest"),
    ],
)
def test_an_address_is_kept_plain(given: str, kept: str) -> None:
    assert base_address(given) == kept


@pytest.mark.parametrize(
    "given",
    [
        *("", "api.acme.dev", "http://api.acme.dev", "ftp://api.acme.dev", "https://", "file:///etc/passwd"),
        *("https://ali:pass@api.acme.dev", "https://api.acme.dev?key=1", "https://api.acme.dev/#x"),
        *("https://api.acme.dev/v1/../admin", "https://api.acme.dev/a b", "https://api.acme.dev\\@evil.example"),
        "https://api.acme.dev/" + "a" * 2100,
    ],
)
def test_other_addresses_are_refused(given: str) -> None:
    with pytest.raises(BadAddress):
        base_address(given)


@pytest.mark.parametrize("path", ["/orders", "/orders/42", "/", "/orders/a%20b", "/files/report.v2.pdf", "/x:y/@me"])
def test_a_path_stands_behind_the_address(path: str) -> None:
    assert target(BASE, path) == BASE + path


@pytest.mark.parametrize(
    "path",
    [
        *("orders", "", "//evil.example/x", "https://evil.example", "/../admin", "/orders/..", "/orders/../../admin"),
        *("/%2e%2e/admin", "/%2E%2E%2Fadmin", "/%252e%252e/admin", "/..%2fadmin", "/..%5cadmin", "/a/./b"),
        *("/orders\\..\\..\\admin", "/orders?x=1", "/orders#x", "/or ders", "/orders\n", "/orders\x00", "/é\t"),
        *("@evil.example/x", ".evil.example/", ":8443/x", "/" + "a" * 2100),
    ],
)
def test_no_path_leads_out_of_it(path: str) -> None:
    with pytest.raises(BadAddress):
        target(BASE, path)


@pytest.mark.parametrize(
    "path",
    [
        *(
            "/orders",
            "/orders/7",
            "/order/7",
            "/posts/3",
            "/post/3",
            "/archive",
            "/addresses",
            "/settings",
            "/newsletter",
        ),
        *("/refunds", "/payments", "/me", "/users.list", "/books", "/runs/9/steps", "/creatives", "/updates", "/sets"),
    ],
)
def test_reading_opens_what_names_a_thing(path: str) -> None:
    refuse_acting(path, {})


@pytest.mark.parametrize(
    "path",
    [
        *("/bot/sendMessage", "/users/3/delete", "/chat.postMessage", "/orders/7:cancel", "/orders/7/refund-now"),
        *("/create_order", "/channels.archive", "/deleteUser", "/subscribe", "/orders/7/approve", "/%64elete"),
    ],
)
def test_reading_opens_nothing_that_says_it_acts(path: str) -> None:
    with pytest.raises(BadAddress, match="only reads"):
        refuse_acting(path, {})


def test_reading_isnt_turned_into_another_request() -> None:
    with pytest.raises(BadAddress):
        refuse_acting("/orders/7", {"_method": "DELETE"})
    for name in (
        "X-HTTP-Method-Override",
        "Host",
        "Cookie",
        "authorization",
        "Proxy-Authorization",
        "X-Forwarded-Host",
    ):
        with pytest.raises(BadAddress):
            checked_headers({name: "x"})
    with pytest.raises(BadAddress):
        checked_headers({"x-api-key": "mine"}, own="X-API-Key")
    with pytest.raises(BadAddress):
        checked_headers({"Accept": "x\r\nHost: evil.example"})
    assert checked_headers({"Accept": "text/csv", "Notion-Version": "2022-06-28"}) == {
        "Accept": "text/csv",
        "Notion-Version": "2022-06-28",
    }


def test_where_a_key_may_go() -> None:
    assert key_header("X-API-Key") == "X-API-Key"
    assert key_header("Authorization") == "Authorization"  # "Token …"
    for name in ("Host", "Cookie", "Content-Length", "X Key", "X-Key:", "Proxy-Authorization"):
        with pytest.raises(BadAddress):
            key_header(name)


PAIR = base64.b64encode(f"ali:{SECRET}".encode()).decode()


@pytest.mark.parametrize(
    ("key", "headers", "params"),
    [
        (Key("none"), {}, {}),
        (Key("bearer", secret=SECRET), {"Authorization": f"Bearer {SECRET}"}, {}),
        (Key("header", "X-API-Key", SECRET), {"X-API-Key": SECRET}, {}),
        (Key("query", "api_key", SECRET), {}, {"api_key": SECRET}),
        (Key("basic", "ali", SECRET), {"Authorization": f"Basic {PAIR}"}, {}),
    ],
)
def test_a_key_travels_in_its_place_and_nowhere_else(key: Key, headers: dict[str, str], params: dict[str, str]) -> None:
    assert (key.auth_headers(), key.params()) == (headers, params)
    assert SECRET not in repr(key)
    assert opened(key.kind, sealed(key)) == key


@pytest.mark.parametrize("key", [Key("bearer", secret=SECRET), Key("query", "k", SECRET), Key("basic", "ali", SECRET)])
def test_an_answer_never_shows_the_key(key: Key) -> None:
    forms = [SECRET, "test-shop%2Bkey%2Fnot-real%3D1234", json.dumps(SECRET)]
    if key.kind == "basic":
        forms += [PAIR, PAIR.rstrip("="), f"Basic {PAIR}"]
    for form in forms:
        blanked = key.blank(f"You sent {form} to us")
        assert "not-real" not in blanked and PAIR.rstrip("=") not in blanked, form
        assert "[key]" in blanked
    nested = key.blank_all({"sent": [{"auth": f"x {SECRET} y", SECRET: 1}], "count": 3, "ok": True, "none": None})
    assert nested == {"sent": [{"auth": "x [key] y", "[key]": 1}], "count": 3, "ok": True, "none": None}


def test_a_key_that_is_a_number_a_user_name_or_has_a_word_before_it() -> None:
    assert Key("query", "k", "9876543210").blank_all({"k": 9876543210}) == {"k": "[key]"}
    assert "real-user" not in Key("basic", "test-real-user-1234", "x").blank("hello test-real-user-1234")
    assert "not-real" not in Key("header", "Authorization", f"Token {SECRET}").blank(f"bad token {SECRET}")
    assert Key("bearer", secret="abc").blank("abc of cooking") == "abc of cooking"  # too short to be told from a word
