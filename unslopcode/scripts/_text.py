"""Text checks shared by the ledger, the org-pack reader and the command lines."""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

# Letters and symbols that draw nothing: the Hangul fillers and the blank braille pattern.
BLANK_RENDERING = frozenset("ᅟᅠㅤﾠ⠀")
# A mark alone draws nothing: a combining mark (Mn, Me) needs a character to attach to, and a format character (Cf) is invisible.
BARE_MARKS = frozenset({"Mn", "Me", "Cf"})


def blank(text) -> bool:
    """True when `text` shows nothing a reader could see: empty, spaces, invisible or blank-rendering characters, or marks alone."""
    return not any(char.isprintable() and not char.isspace() and char not in BLANK_RENDERING
                   and unicodedata.category(char) not in BARE_MARKS for char in text)


WHOLE_NUMBER = re.compile(r"-?[0-9]+")


def whole_number(text: str) -> Optional[int]:
    """The integer an option value spells, or None. Only ASCII digits and a leading minus count: int() alone also takes
    `1_0`, ` 3`, `+3` and digits of other scripts, which no one writes meaning a count."""
    return int(text) if WHOLE_NUMBER.fullmatch(text) else None
