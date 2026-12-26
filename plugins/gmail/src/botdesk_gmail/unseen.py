"""What an email's HTML does that no text shows: where its links lead, what it loads from elsewhere, and words that
only some mail programs show.

An approval card shows a draft's text (`drafts.py`). BotDesk didn't write the draft, so whatever else is in it has to
be found, and anything this doesn't know is refused: a person can still send it from Gmail."""

import re
from html.parser import HTMLParser

# Loads what they name when the mail is opened. A picture that came along (`cid:`) is an attachment, which the card
# names; one written into the mail (`data:`) isn't on the card either.
_LOADS = {"src", "srcset", "background", "poster", "data", "lowsrc", "dynsrc", "xlink:href"}
# Not text, not formatting: words that show in some programs, things to fill in, or another meaning for every link.
_ODD_TAGS = {
    "audio", "base", "button", "canvas", "embed", "form", "iframe", "input", "link", "math", "noscript", "object",
    "select", "svg", "textarea", "video",
}  # fmt: skip
# In a style: an address, words, and the backslash that can write both differently.
_ODD_STYLE = re.compile(r"url\((?!\s*[\"']?cid:)|@import|image-set|\bsrc\(|(?<![\w-])content\s*:|\\", re.IGNORECASE)


class _Unseen(HTMLParser):
    def __init__(self, shown: str) -> None:
        super().__init__(convert_charrefs=True)
        self.shown = shown
        self.links: list[str] = []
        self.odd: str | None = None  # the first thing found, in words
        self._in_style = False

    def _found(self, what: str) -> None:
        self.odd = self.odd or what

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._in_style = tag == "style"
        if tag in _ODD_TAGS:
            self._found(f"a <{tag}>")
        for name, value in attrs:
            address = " ".join((value or "").split())
            if name in _LOADS and address and not address.lower().startswith("cid:"):
                self._found(f"a picture or something else loaded from {_short(address)}")
            elif name == "style" and _ODD_STYLE.search(value or ""):
                self._found("a style that can load or say something")
            elif name == "alt" and address and address not in self.shown:
                self._found("words in place of a picture")
            elif name == "href" and tag in ("a", "area") and address and not address.startswith("#"):
                self.links.append(address)

    def handle_endtag(self, tag: str) -> None:
        self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style and _ODD_STYLE.search(data):
            self._found("a style that can load or say something")

    def handle_comment(self, data: str) -> None:
        if data.lstrip().lower().startswith("[if"):
            self._found("a part only Outlook shows")

    def unknown_decl(self, data: str) -> None:
        self._found("a part only some mail programs show")


def _short(address: str) -> str:
    address = address.replace(" ", "%20")
    return address if len(address) <= 100 else address[:100] + "…"


def unseen(markup: str, shown: str) -> str | None:
    """What a mail with this HTML does that somebody who read only `shown` (its text and the names of what is
    attached) doesn't know, as a sentence. None: nothing."""
    parser = _Unseen(" ".join(shown.split()))
    parser.feed(markup)
    parser.close()
    if parser.odd:
        return f"Its formatted (HTML) version has {parser.odd}, which the card can't show."
    for link in parser.links:
        if not _is_written(link, shown):
            return f"It has a link to {_short(link)}, which the card doesn't show."
    return None


def _is_written(link: str, shown: str) -> bool:
    """Whether a reader sees this address, whole and not as a part of another one."""
    address = link[len("mailto:") :] if link.lower().startswith("mailto:") else link
    whole = re.escape(address.rstrip("/"))
    return bool(whole) and bool(re.search(rf"(?<![\w.@/%+=?&#~-]){whole}/?(?![\w/?&=#%+~@-]|[.:,;!$*'(]\w)", shown))
