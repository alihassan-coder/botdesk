"""Web Push's encryption and signature, against the examples printed in RFC 8291 and RFC 8292."""

import json
from datetime import UTC, datetime

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from src.core import web_push
from src.core.web_push import BadSubscription, decode, encode

# RFC 8291 §5 and Appendix A.
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
BROWSER_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
SENDER_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
SENDER_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
MESSAGE = b"When I grow up, I want to be a watermelon"
BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)

# RFC 8292 §2.4.
VAPID_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJhbGciOiJFUzI1NiJ9.eyJhdWQiOiJodHRwczovL3"
    "B1c2guZXhhbXBsZS5uZXQiLCJleHAiOjE0NTM1MjM3NjgsInN1YiI6Im1ha"
    "Wx0bzpwdXNoQGV4YW1wbGUuY29tIn0.i3CYb7t4xfxCDquptFOepC9GAu_H"
    "LGkMlMuCGSK2rpiUfnK9ojFwDXb1JrErtmysazNjjvW2L9OkSSHzvoD1oA"
)
VAPID_KEY = "BA1Hxzyi1RUM1b5wjxsn7nGxAszw2u61m164i3MrAIxHF6YK5h4SDYic-dRuU_RCPCfA5aq9ojSwk5Y2EmClBPs"


def _verified(token: str, key: str) -> tuple[dict[str, str], dict[str, str | int]]:
    """The token's head and claims, once its signature proved to be that key's."""
    signed, _, signature = token.rpartition(".")
    raw = decode(signature)
    numbers = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(key))
    public.verify(numbers, signed.encode(), ec.ECDSA(hashes.SHA256()))
    head, claims = signed.split(".")
    return json.loads(decode(head)), json.loads(decode(claims))


def test_a_message_is_encrypted_as_the_rfcs_example() -> None:
    body = web_push.encrypt(MESSAGE, p256dh=BROWSER_PUBLIC, auth=AUTH, salt=decode(SALT), sender_key=SENDER_PRIVATE)

    assert encode(body) == BODY
    assert web_push.public_key(SENDER_PRIVATE) == SENDER_PUBLIC


def test_the_same_message_never_looks_the_same_twice() -> None:
    first, second = (web_push.encrypt(MESSAGE, p256dh=BROWSER_PUBLIC, auth=AUTH) for _ in range(2))

    assert first != second
    assert first[:16] != second[:16]  # a new salt each time, or the encryption would leak


def test_the_token_reads_and_signs_as_the_rfcs_example() -> None:
    head, claims = _verified(VAPID_TOKEN, VAPID_KEY)  # the RFC's own passes this test's check

    key = web_push.new_private_key()
    at = datetime.fromtimestamp(int(claims["exp"]), UTC) - web_push.TOKEN_LIFE
    header = web_push.authorization(
        "https://push.example.net/p/JzLQ3raZJfFBR0aqvOMsLrt54w4rJUsV",
        private_key=key,
        contact="mailto:push@example.com",
        now=at,
    )

    scheme, token, public = header.replace(",", "").split(" ")
    assert (scheme, public) == ("vapid", f"k={web_push.public_key(key)}")
    ours = token.removeprefix("t=")
    assert _verified(ours, web_push.public_key(key)) == (head, claims)
    assert ours.rpartition(".")[0] == VAPID_TOKEN.rpartition(".")[0]  # the same bytes were signed
    with pytest.raises(InvalidSignature):
        _verified(ours, VAPID_KEY)


@pytest.mark.parametrize("host", ["push.example.net:443", "PUSH.Example.net", "Push.Example.NET:443"])
def test_the_token_names_the_push_services_origin_however_its_address_is_written(host: str) -> None:
    key = web_push.new_private_key()
    header = web_push.authorization(
        f"https://{host}/p/abc", private_key=key, contact="mailto:push@example.com", now=datetime.now(UTC)
    )

    token = header.split(",")[0].removeprefix("vapid t=")
    assert _verified(token, web_push.public_key(key))[1]["aud"] == "https://push.example.net"


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://push.example.net/abc",
        "ftp://push.example.net/abc",
        "https://push.example.net:8080/abc",
        "https://ali:secret@push.example.net/abc",
        "https:///abc",
        "https://push.example.net/a b",
        "https://push.example.net/a\nHost: other",
        "https://push.example.net/" + "a" * web_push.MAX_ENDPOINT,
        "https://push.example.net:port/abc",
        "https://a..com/x",
        f"https://{'a' * 64}.com/x",
        "https://xn--/x",
        "https://xn--a.com/x",
        "https://[v1.a]/x",
        "https://[2001:db8::1]/x",
        "https://localhost/x",
        "",
    ],
)
def test_what_is_no_push_address_is_refused(endpoint: str) -> None:
    with pytest.raises(BadSubscription):
        web_push.check_endpoint(endpoint)


@pytest.mark.parametrize(
    ("p256dh", "auth"),
    [
        ("", AUTH),
        ("not base64!", AUTH),
        (BROWSER_PUBLIC[:-4], AUTH),  # too short
        (encode(b"\x04" + b"\x01" * 64), AUTH),  # not on the curve
        (BROWSER_PUBLIC, encode(b"short")),
    ],
)
def test_keys_no_browser_gives_out_are_refused(p256dh: str, auth: str) -> None:
    with pytest.raises(BadSubscription):
        web_push.check_keys(p256dh, auth)
