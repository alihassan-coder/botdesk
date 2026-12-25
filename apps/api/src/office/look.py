"""How BotDesk's files look: near-black words on white, light grey rules, one calm blue. No logo and no brand: the
file is the person's own."""

import unicodedata

INK = "18181B"  # words
SOFT = "71717A"  # captions, page numbers, axes
QUIET = "52525B"  # a quote
RULE = "D4D4D8"  # lines
SHADE = "F4F4F5"  # behind a table's headings and code
LINK = "1D5FB4"
FONT = "Calibri"  # on every computer with Office; others put their own in its place
MONO = "Consolas"
# For charts, in this order: told apart also by people who are colour-blind (checked with the dataviz validator).
SERIES = ("257DE0", "F47230", "00B894", "F2A600", "EE7FAC", "008A17", "6A4CE2", "EC4647")


def reads_right_to_left(text: str) -> bool:
    """Arabic, Urdu, Hebrew and the like: the first letter that has a direction decides."""
    for char in text:
        direction = unicodedata.bidirectional(char)
        if direction in ("R", "AL"):
            return True
        if direction == "L":
            return False
    return False
