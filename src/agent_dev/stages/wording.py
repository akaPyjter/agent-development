"""Words that sound like a requirement and cannot be checked."""

from __future__ import annotations

import re
from collections.abc import Iterable

from agent_dev.target.evidence import straight

VAGUE = re.compile(
    r"\b(user[- ]friendly|intuitive(ly)?|seamless(ly)?|appropriate(ly)?|proper(ly)?|correctly|"
    r"as (needed|expected|usual)|if (needed|necessary|possible)|easy to use|and so on|quickly)\b"
    r"|\betc\b",
    re.IGNORECASE,
)
# between double quotes, or between single ones that are not apostrophes
_QUOTED = re.compile(r'"[^"]*"|(?<![A-Za-z])\'[^\'\n]*\'(?![A-Za-z])')


def vague(texts: Iterable[str]) -> list[str]:
    """The promises that use such a word, with the word. What the application says word for word
    may be as vague as it likes."""
    own_words = {text: _QUOTED.sub("", straight(text)) for text in texts}
    return [f'"{m[0]}" in: {text}' for text, own in own_words.items() if (m := VAGUE.search(own))]
