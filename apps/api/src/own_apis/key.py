"""How the key of an organization's own API travels, and how it stays unseen (ADR 0060). A bot never gets the key.
What comes back is searched for it, because some APIs repeat what they were sent."""

import base64
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import quote, quote_plus

KeyKind = Literal["none", "bearer", "header", "query", "basic"]
BLANK = "[key]"
SHORTEST = 6  # shorter than that, a "key" is a word that answers hold for other reasons


@dataclass(frozen=True)
class Key:
    """The key and its place. Its repr says neither."""

    kind: KeyKind
    name: str = ""  # the header, the query parameter, or the user name for "basic"
    secret: str = field(default="", repr=False)

    def auth_headers(self) -> dict[str, str]:
        if self.kind == "bearer":
            return {"Authorization": f"Bearer {self.secret}"}
        if self.kind == "header":
            return {self.name: self.secret}
        if self.kind == "basic":
            return {"Authorization": f"Basic {self._pair()}"}
        return {}

    def params(self) -> dict[str, str]:
        return {self.name: self.secret} if self.kind == "query" else {}

    @property
    def header_name(self) -> str | None:
        """The header it goes in, which nobody else may set."""
        return next(iter(self.auth_headers()), None)

    def blank(self, text: str) -> str:
        """`text` without the key, in every form it may come back in."""
        if self.kind == "none":
            return text
        for form in sorted(self._forms(), key=len, reverse=True):
            text = text.replace(form, BLANK)
        return text

    def blank_all(self, value: Any) -> Any:
        """The same for everything in a JSON answer, names of fields included."""
        if isinstance(value, str):
            return self.blank(value)
        if isinstance(value, dict):
            return {self.blank(str(name)): self.blank_all(each) for name, each in value.items()}
        if isinstance(value, list):
            return [self.blank_all(each) for each in value]
        # A key of digits only may come back as a number.
        return BLANK if self.kind != "none" and len(self._hidden) >= SHORTEST and str(value) == self._hidden else value

    @property
    def _hidden(self) -> str:
        """What nobody may see. Some APIs take their key as the user name, without a password; any other user name is
        no secret, and answers hold it for good reasons (a customer's email address)."""
        return self.secret or (self.name if self.kind == "basic" else "")

    def _pair(self) -> str:
        return base64.b64encode(f"{self.name}:{self.secret}".encode()).decode()

    def _forms(self) -> set[str]:
        plain = self._hidden
        forms = {plain, quote(plain, safe=""), quote_plus(plain), json.dumps(plain)[1:-1]}
        # "Bearer sk-…" given as a header's whole value: the key itself comes back without its first word.
        forms |= {part for part in plain.split() if len(part) >= 2 * SHORTEST}
        if self.kind == "basic":
            pair = self._pair()
            forms |= {pair, pair.rstrip("="), quote(pair, safe="")}
        return {form for form in forms if len(form) >= SHORTEST}


def sealed(key: Key) -> str:
    """What the vault keeps."""
    return json.dumps({"name": key.name, "secret": key.secret})


def opened(kind: str, text: str | None) -> Key:
    if kind not in ("bearer", "header", "query", "basic") or not text:
        return Key("none")
    saved: Mapping[str, str] = json.loads(text)
    return Key(kind, saved["name"], saved["secret"])  # type: ignore[arg-type]  # one of the four, checked above
