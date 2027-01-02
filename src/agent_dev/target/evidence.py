"""Does what is given as proof exist: a quote in a file, a page of the web, a test?"""

from __future__ import annotations

import re
import string
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote as percent_encoded
from urllib.parse import urlsplit

# quotation marks as other languages and word processors write them
_DOUBLE, _SINGLE = "“”„‟«»", "‘’‚‛‹›"
_STRAIGHT = str.maketrans(dict.fromkeys(_DOUBLE, '"') | dict.fromkeys(_SINGLE, "'"))
_EMPHASIS = str.maketrans("", "", "*`")
_ADDRESS = re.compile(rf"https?://[^\s<>\"'`\\\[\]{_DOUBLE}{_SINGLE}]+")
_TEST_FILE = re.compile(
    r"(^|/)(tests?/.*|__tests__/.*|test_[^/]*\.py|[^/]*_test\.(py|go)|[^/]*\.(test|spec)\.\w+)$"
)


def is_test_file(path: str) -> bool:
    """By where it lies or how it is named, as the usual test runners find it."""
    return _TEST_FILE.search(path) is not None


def straight(text: str) -> str:
    """The text with the quotation marks of a keyboard."""
    return text.translate(_STRAIGHT)


def plain(text: str) -> str:
    """The words on one line, without markdown emphasis: layout is not part of a quote."""
    return " ".join(straight(text).translate(_EMPHASIS).split())


def inside(root: Path, file: str) -> str | None:
    """The file as a path relative to `root`, or None when there is no such file in it."""
    name = re.sub(r":\d+(-\d+)?$", "", file.strip().strip("`"))  # agents like to add line numbers
    if not name:
        return None
    try:
        path = (root / name).resolve()
        if path.is_file():
            return path.relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):  # not a path at all, or outside
        pass
    return None


def is_quoted(root: Path, file: str, quote: str) -> bool:
    without_numbers = re.sub(r"(?m)^\s*\d+[\t→]", "", quote)  # agents see files with line numbers
    name, words = inside(root, file), plain(without_numbers)
    if not name or not words:
        return False
    return words in plain((root / name).read_text(encoding="utf-8", errors="replace"))


def address(url: str) -> str:
    """One form for one page of the web, to compare: no scheme, no fragment, no closing slash.

    Empty for what is not a web address.
    """
    url = url.strip()
    if any(char.isspace() for char in url):
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return ""
    query = f"?{parts.query}" if parts.query else ""
    # a browser shows `/Łódź` for the `/%C5%81%C3%B3d%C5%BA` that it sends
    page = f"{parts.path.rstrip('/')}{query}"
    page = percent_encoded(page, safe=string.punctuation, errors="replace")
    return f"{parts.netloc.lower()}{page}"


def addresses(text: str) -> set[str]:
    """Every web address that is written in a text, in the form of `address`."""
    found = set()
    for url in _ADDRESS.findall(text):
        # what closes the sentence or the brackets around an address is not a part of it
        while url[-1] in ".,;:!?*…" or (url[-1] == ")" and url.count("(") < url.count(")")):
            url = url[:-1]
        found.add(address(url))
    return found - {""}


def _number(item: str) -> re.Pattern[str]:
    """`test_ac_2_...`, `test_AC2` and "AC-2 shows ..." belong to AC-2, `test_sec_1` to SEC-1."""
    prefix, _, number = item.rpartition("-")
    return re.compile(rf"(?<![a-z0-9]){prefix}[-_ ]?0*{number}(?!\d)", re.IGNORECASE)


def mentions(test_name: str, item: str) -> bool:
    """Whether a test names this criterion (AC-n) or this protection (SEC-n)."""
    return _number(item).search(test_name) is not None


def find_test(name: str, criterion: str, files: Mapping[str, str]) -> tuple[str, str] | None:
    """The file that holds a test of a criterion, and the words in it that name the test.

    `files` are paths with their text. A test runner puts the blocks around a test in front of its
    name, and parameters behind it: "Filter > AC-4 shows a message", `test_ac_4_message[done]`.
    """
    number = _number(criterion)
    whole = re.sub(r"^([^\s\[]+)\[.*\]$", r"\1", name)
    title = name[found.start() :] if (found := number.search(name)) else ""
    for words in filter(None, (whole, title)):
        for path, text in files.items():
            if words in text:
                return path, words
    # its name is put together when it runs, so only the number leads to it
    for path, text in files.items():
        if found := number.search(text):
            return path, found[0]
    return None
