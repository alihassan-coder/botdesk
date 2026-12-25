"""Where a bot's call to an own API may go, and that nobody sees its key (ADR 0060). Tables of tricks."""

import base64
import json

import pytest

from src.own_apis.address import (
    BadAddress,
    base_address,
    checked_headers,
    key_header,
    refuse_turning,
    target,
)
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
        # As Tomcat and others read them.
        *("/..;/..;/manager/html", "/%2e%2e;x=1/admin", "/a/..%00/x", "/.%0a./x", "/..%3b/x", "/..%20/x"),
    ],
)
def test_no_path_leads_out_of_it(path: str) -> None:
    with pytest.raises(BadAddress):
        target(BASE, path)


@pytest.mark.parametrize(
    "name",
    [
        *("_method", ".method", " _method", "\t_METHOD", "_method[]", "_method[0]", "_method\x00x", "-method"),
        *("X-HTTP-Method-Override", "x.http.method.override", "x_http_method", "_http_method", "method_override"),
    ],
)
def test_no_name_turns_a_request_into_another_one(name: str) -> None:
    with pytest.raises(BadAddress, match="another one"):
        refuse_turning(["page", name])
    refuse_turning(["method", "payment_method", "shipping_methods", "x"])  # plain names


def test_headers_that_arent_a_bots_to_set() -> None:
    for name in (
        "X-HTTP-Method-Override",
        "X_HTTP_Method_Override",
        "X-Method",
        "X_Real_IP",
        "Host",
        "Cookie",
        "authorization",
        "Proxy-Authorization",
        "X-Forwarded-Host",
    ):
        with pytest.raises(BadAddress):
            checked_headers({name: "x"})
    for name in ("x-api-key", "X_API_Key"):
        with pytest.raises(BadAddress):
            checked_headers({name: "mine"}, own="X-API-Key")
    with pytest.raises(BadAddress):
        checked_headers({"X-Note": "caf\u00e9"})  # no header holds it
    with pytest.raises(BadAddress):
        checked_headers({"Accept": "x\r\nHost: evil.example"})
    assert checked_headers({"Accept": "text/csv", "Notion-Version": "2022-06-28"}) == {
        "Accept": "text/csv",
        "Notion-Version": "2022-06-28",
    }


def test_where_a_key_may_go() -> None:
    assert key_header("X-API-Key") == "X-API-Key"
    assert key_header("Authorization") == "Authorization"  # "Token …"
    for name in ("Host", "Cookie", "Content-Length", "X Key", "X-Key:", "Proxy-Authorization", "X-HTTP-Method"):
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
    # A user name is the key when there's no password. With one it's no secret: answers name the customer they are of.
    assert Key("basic", "test-real-user-1234").blank("hello test-real-user-1234") == "hello [key]"
    assert Key("basic", "9876543210").blank_all([9876543210, 7]) == ["[key]", 7]
    named = Key("basic", "anna@acme.dev", SECRET).blank(f"anna@acme.dev, anna%40acme.dev, {SECRET}")
    assert named == "anna@acme.dev, anna%40acme.dev, [key]"
    assert "not-real" not in Key("header", "Authorization", f"Token {SECRET}").blank(f"bad token {SECRET}")
    assert Key("bearer", secret="abc").blank("abc of cooking") == "abc of cooking"  # too short to be told from a word
