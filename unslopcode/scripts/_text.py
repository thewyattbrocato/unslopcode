"""Text checks shared by the ledger and the org-pack reader."""
from __future__ import annotations

import unicodedata

# Letters and symbols that draw nothing: the Hangul fillers and the blank braille pattern.
BLANK_RENDERING = frozenset("ᅟᅠㅤﾠ⠀")
# A mark alone draws nothing: a combining mark (Mn, Me) needs a character to attach to, and a format character (Cf) is invisible.
BARE_MARKS = frozenset({"Mn", "Me", "Cf"})


def blank(text) -> bool:
    """True when `text` shows nothing a reader could see: empty, spaces, invisible or blank-rendering characters, or marks alone."""
    return not any(char.isprintable() and not char.isspace() and char not in BLANK_RENDERING
                   and unicodedata.category(char) not in BARE_MARKS for char in text)
