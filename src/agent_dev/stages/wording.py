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
# claims about quality that a design can make without saying what happens
CLAIMS = re.compile(
    r"\b(securely|in a secure (way|manner)|robust(ly|ness)?|scalab(le|ility)|scales? well|"
    r"best[- ]practi[cs]es?|industry[- ]standards?|production[- ]ready|future[- ]proof|performant|"
    r"saniti[sz](e[sd]?|ing|ation))\b",
    re.IGNORECASE,
)
# between double quotes, between single ones that are not apostrophes, or written as code
_QUOTED = re.compile(r'"[^"]*"|(?<![A-Za-z])\'[^\'\n]*\'(?![A-Za-z])|`[^`\n]*`')


def vague(texts: Iterable[str], also: re.Pattern[str] | None = None) -> list[str]:
    """The promises that use such a word, or one of `also`, with the word. What the application says
    word for word, and what is written as code, may be as vague as it likes."""
    found = []
    for text in dict.fromkeys(texts):
        own = _QUOTED.sub("", straight(text))
        if match := VAGUE.search(own) or (also and also.search(own)):
            found.append(f'"{match[0]}" in: {text}')
    return found
