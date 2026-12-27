"""Does a quote that an agent gives really stand in the file it names?"""

from __future__ import annotations

import re
from pathlib import Path

_SAME = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "*": None, "`": None})


def plain(text: str) -> str:
    """The words on one line, without markdown emphasis: layout is not part of a quote."""
    return " ".join(text.translate(_SAME).split())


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
