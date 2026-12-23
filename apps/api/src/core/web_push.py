"""Web Push, as the browsers' push services want it (ADR 0048): the message encrypted so only the
person's browser can read it (RFC 8291, `aes128gcm`), and a signed note saying which server sends it
(RFC 8292, VAPID). Pure functions over `cryptography`; `tests/push/test_web_push.py` checks them against
the examples published in both RFCs.

Everything about a subscription comes from a browser, so from anyone: `check_keys` and `check_endpoint`
say no to what can't be one. Whether the address may be reached is `core/url_guard.py`'s, at each send.
"""

import base64
import json
import os
import re
import struct
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

RECORD_SIZE = 4096
MAX_PAYLOAD = 3000  # push services take 4096 bytes in all; ours are a few hundred
AUTH_BYTES = 16
POINT_BYTES = 65  # an uncompressed P-256 point: 0x04, x, y
MAX_ENDPOINT = 1024
TOKEN_LIFE = timedelta(hours=12)  # RFC 8292: 24 hours at most
# A host as the internet writes one: labels of 1 to 63 letters, digits and hyphens. No `xn--`: no push service
# has such a name, and one that can't be decoded only fails once it's looked up.
_LABEL = r"(?!xn--)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"(?=.{{1,253}}$)(?:{_LABEL}\.)+{_LABEL}")


class BadSubscription(ValueError):
    """Not something a browser's push service gives out."""


def encode(raw: bytes) -> str:
    """Base64url without padding, as everything here is written."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except ValueError as error:
        raise BadSubscription("Not base64url.") from error


def new_private_key() -> str:
    """A P-256 private key, as the 32 bytes of its number."""
    return encode(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))


def _private(key: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(decode(key), "big"), ec.SECP256R1())


def _point(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def public_key(private_key: str) -> str:
    """The public half: what the browser is given to subscribe with (`applicationServerKey`)."""
    return encode(_point(_private(private_key)))


def _browser_key(p256dh: str) -> tuple[bytes, ec.EllipticCurvePublicKey]:
    point = decode(p256dh)
    if len(point) != POINT_BYTES:
        raise BadSubscription("Not a P-256 key.")
    try:
        return point, ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError as error:  # a point that isn't on the curve
        raise BadSubscription("Not a P-256 key.") from error


def check_keys(p256dh: str, auth: str) -> None:
    _browser_key(p256dh)
    if len(decode(auth)) != AUTH_BYTES:
        raise BadSubscription("Not a push secret.")


def check_endpoint(endpoint: str) -> str:
    """The address as it is, when it can be a push service's: https on its usual port, no user name."""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError as error:
        raise BadSubscription("Not an address.") from error
    plain = endpoint.isascii() and endpoint.isprintable() and " " not in endpoint
    if not plain or len(endpoint) > MAX_ENDPOINT or parts.scheme != "https" or not parts.hostname:
        raise BadSubscription("Not a push service's address.")
    if "[" in parts.netloc or not _HOST.fullmatch(parts.hostname):
        raise BadSubscription("Not a push service's address.")
    if port not in (None, 443) or parts.username is not None or parts.password is not None or parts.fragment:
        raise BadSubscription("Not a push service's address.")
    return endpoint


def _derive(secret: bytes, *, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt(
    message: bytes, *, p256dh: str, auth: str, salt: bytes | None = None, sender_key: str | None = None
) -> bytes:
    """The request's body (RFC 8291 §3.4). `salt` and `sender_key` are new for every message; only the
    test of the RFC's example gives them."""
    if len(message) > MAX_PAYLOAD:
        raise ValueError(f"A push message is at most {MAX_PAYLOAD} bytes.")
    salt = salt or os.urandom(16)
    sender = _private(sender_key or new_private_key())
    sender_point = _point(sender)
    browser_point, browser = _browser_key(p256dh)
    shared = sender.exchange(ec.ECDH(), browser)
    both = b"WebPush: info\x00" + browser_point + sender_point
    material = _derive(shared, salt=decode(auth), info=both, length=32)
    key = _derive(material, salt=salt, info=b"Content-Encoding: aes128gcm\x00", length=16)
    nonce = _derive(material, salt=salt, info=b"Content-Encoding: nonce\x00", length=12)
    header = salt + struct.pack("!LB", RECORD_SIZE, len(sender_point)) + sender_point
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)  # 0x02: the last (only) record


def authorization(endpoint: str, *, private_key: str, contact: str, now: datetime) -> str:
    """The `Authorization` header: a token for this push service only, signed with the server's key.
    `contact`: where its people can reach whoever runs this server (`https:` or `mailto:`)."""
    claims = {
        "aud": f"https://{urlsplit(endpoint).hostname}",  # its origin: lower case, without the usual port
        "exp": int((now + TOKEN_LIFE).timestamp()),
        "sub": contact,
    }
    head = {"typ": "JWT", "alg": "ES256"}
    unsigned = ".".join(encode(json.dumps(part, separators=(",", ":")).encode()) for part in (head, claims))
    r, s = decode_dss_signature(_private(private_key).sign(unsigned.encode(), ec.ECDSA(hashes.SHA256())))
    signature = encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={unsigned}.{signature}, k={public_key(private_key)}"
