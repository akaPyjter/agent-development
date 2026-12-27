"""`KNOWLEDGE_BASE.md` in the root of the target repository: what its code does not say by itself.

Agents read the file and propose changes; only this module writes it. Every fact is one numbered
entry with a source that was checked. A change touches its own entry and nothing else, so whatever
people write into the file stays as it is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, Field

from agent_dev.target.evidence import inside, is_quoted, plain

FILE_NAME = "KNOWLEDGE_BASE.md"
MAX_ENTRIES = 60  # every agent reads the whole file
MAX_TEXT = 300
MAX_QUOTE = 160

Section = Literal["purpose", "terms", "rules", "decisions", "limits", "pitfalls"]
TITLES: dict[str, str] = dict(
    zip(
        get_args(Section),
        ("Purpose and users", "Terms", "Business rules", "Decisions", "Limits", "Pitfalls"),
        strict=True,
    )
)
NOTES = "Notes"
NEW_FILE = f"""# Knowledge base

What the code of this application does not say by itself: who it is for, what its words mean, the
rules it follows, what was decided and why. The Analyst of agent-dev keeps the numbered entries up
to date, and each of them names its source. Your own notes belong under "{NOTES}": they are read
and never changed.

## {NOTES}
"""

ENTRY = re.compile(r"^- \*\*(K-\d+)\*\* (.*)$")
CODE_SOURCE = re.compile(r'^\s+Source: `([^`]+)`, "(.*)"$')


class KnowledgeChange(BaseModel):
    """One change to KNOWLEDGE_BASE.md. An entry is one fact."""

    action: Literal["add", "update", "remove"]
    id: str = Field("", description="update, remove: the number of the entry, for example K-3.")
    section: Section | None = Field(
        None,
        description="add: purpose (what the application is for and who uses it), terms (what a "
        "word means here, and the words not to use for it), rules (what must always hold), "
        "decisions (what was chosen or rejected, and why), limits (what it cannot do), pitfalls "
        "(what surprises people who change it).",
    )
    text: str = Field(
        "",
        max_length=MAX_TEXT,
        description="add, update: the fact in one or two plain sentences that make sense alone.",
    )
    source: Literal["code", "user"] = Field(
        "code",
        description="code: the quote is in a file of the repository. user: it is in the request "
        "or in an answer of the user.",
    )
    file: str = Field("", description="source code: path of that file, relative to the repository.")
    quote: str = Field(description="The exact words that prove the change, copied.")
    why: str = Field(
        description="What a later feature would get wrong without the fact. remove: what made it "
        "false."
    )


class KnowledgeUpdate(BaseModel):
    """What the Analyst returns when it only keeps the file."""

    changes: list[KnowledgeChange] = Field([], description="Often none.")


class KnowledgeReport(BaseModel):
    """What came of the proposed changes."""

    created: bool = False
    applied: list[str] = []
    refused: list[str] = []


@dataclass(frozen=True)
class Entry:
    id: str
    text: str
    file: str  # empty when the source is not a file
    quote: str
    lines: tuple[int, int]  # from, up to but not including


def is_knowledge_base(path: str) -> bool:
    return path.lower() == FILE_NAME.lower()


def find(repo: Path) -> Path | None:
    """The file, however its name is written: KNOWLEDGE_BASE.md, KNOWLEDGE_BASE.MD, ..."""
    matches = (path for path in repo.iterdir() if is_knowledge_base(path.name) and path.is_file())
    return next(matches, None)


def entries(text: str) -> list[Entry]:
    lines = [line.rstrip("\r") for line in text.split("\n")]
    found = []
    for number, line in enumerate(lines):
        if not (match := ENTRY.match(line)):
            continue
        end = number + 1
        while end < len(lines) and lines[end].startswith((" ", "\t")) and lines[end].strip():
            end += 1
        words, file, quote = [match[2]], "", ""
        for more in lines[number + 1 : end]:
            if source := CODE_SOURCE.match(more):
                file, quote = source.groups()
            elif not more.lstrip().startswith("Source:"):
                words.append(more.strip())
        found.append(Entry(match[1], " ".join(words), file, quote, (number, end)))
    return found


def outdated(repo: Path) -> list[Entry]:
    """Entries whose source is not in the code any more."""
    if not (path := find(repo)):
        return []
    known = entries(path.read_text(encoding="utf-8", errors="replace"))
    return [entry for entry in known if entry.file and not is_quoted(repo, entry.file, entry.quote)]


def pointer(repo: Path) -> str:
    """For every agent: that the file exists. Empty when it does not."""
    if not (path := find(repo)):
        return ""
    return (
        f"`{path.name}` holds what earlier work learned about this application: its terms, rules, "
        "decisions and limits. Read it first."
    )


def state(repo: Path) -> str:
    """For an agent that keeps the file: what is there and what needs attention."""
    if not (path := find(repo)):
        return (
            f"There is no {FILE_NAME} yet. The facts you return create it, so lay its foundation "
            "in up to ten entries: what the application is for, who uses it, its central terms, "
            "and the rules and limits that somebody new would get wrong."
        )
    count = len(entries(path.read_text(encoding="utf-8", errors="replace")))
    text = f"`{path.name}` has {count} of at most {MAX_ENTRIES} numbered entries."
    if old := outdated(repo):
        text += (
            " The source of these is not in the code any more, so correct or remove each of them: "
            + ", ".join(entry.id for entry in old)
            + "."
        )
    return text


# --- writing ---


def update(repo: Path, changes: list[KnowledgeChange], user_words: str) -> KnowledgeReport:
    """Apply the changes whose source checks out. The others are reported, not written."""
    report = KnowledgeReport()
    path = find(repo)
    try:
        text = path.read_bytes().decode("utf-8") if path else NEW_FILE
    except UnicodeDecodeError:
        report.refused = [f"{path.name} is not UTF-8 text, so nothing was changed"]
        return report
    ending = "\r" if "\r\n" in text else ""
    highest = max((int(entry.id[2:]) for entry in entries(text)), default=0)
    for change in changes:
        if problem := _problem(repo, text, change, user_words):
            report.refused.append(f"{change.action} {change.id or change.text}: {problem}")
            continue
        if change.action == "add":  # not a number that was removed a moment ago
            highest += 1
        lines = text.split("\n")
        report.applied.append(_apply(repo, lines, change, f"K-{highest}", ending))
        text = "\n".join(lines)
    if report.applied:
        if not text.endswith("\n"):
            text += f"{ending}\n"
        (path or repo / FILE_NAME).write_bytes(text.encode("utf-8"))
        report.created = path is None
    return report


def _problem(repo: Path, text: str, change: KnowledgeChange, user_words: str) -> str:
    """Why a change cannot be made, or an empty string."""
    known = {entry.id: entry for entry in entries(text)}
    if change.action != "add" and change.id not in known:
        return "there is no such entry"
    if change.action != "remove" and not change.text.strip():
        return "it has no text"
    if change.action == "add":
        if change.section is None:
            return "it names no section"
        if len(known) >= MAX_ENTRIES:
            return f"the file is full ({MAX_ENTRIES} entries)"
        for entry in known.values():
            if plain(entry.text).lower() == plain(change.text).lower():
                return f"{entry.id} says the same"
    if change.source == "user":
        proven = bool(plain(change.quote)) and plain(change.quote) in plain(user_words)
        return "" if proven else "the user did not say what it quotes"
    if is_quoted(repo, change.file, change.quote):
        return ""
    if change.action == "remove":
        entry = known[change.id]
        if entry.file and not is_quoted(repo, entry.file, entry.quote):
            return ""  # what proved it is gone
    return f"the quote is not in {change.file or 'a file'}"


def _entry_lines(repo: Path, number: str, change: KnowledgeChange) -> list[str]:
    if change.source == "user":
        place = f"user, {date.today()}"
    else:
        place = f"`{inside(repo, change.file)}`"
    quote = " ".join(change.quote.split())[:MAX_QUOTE].rstrip()
    return [f"- **{number}** {' '.join(change.text.split())}", f'  Source: {place}, "{quote}"']


def _apply(
    repo: Path, lines: list[str], change: KnowledgeChange, new_number: str, ending: str
) -> str:
    """Make one change in the lines of the file. Returns what was done, for the documents."""
    known = {entry.id: entry for entry in entries("\n".join(lines))}
    fact = " ".join(change.text.split())
    if change.action == "add":
        number = new_number
        start = end = _end_of_section(lines, TITLES[change.section], ending)
        done = f"added {number} to {TITLES[change.section]}: {fact}"
    else:
        number, (start, end) = change.id, known[change.id].lines
        done = f"changed {number}: {fact}"
    if change.action == "remove":
        del lines[start:end]
        if 0 < start < len(lines) and not (lines[start - 1].strip() or lines[start].strip()):
            del lines[start]  # one empty line is enough where the entry was
        return f"removed {number}: {known[number].text} Why: {change.why}"
    lines[start:end] = [line + ending for line in _entry_lines(repo, number, change)]
    return done


def _end_of_section(lines: list[str], title: str, ending: str) -> int:
    """Where the next entry of a section goes. Adds the section when it is missing."""

    def heading(name: str) -> int | None:
        wanted = f"## {name}".lower()
        return next((i for i, line in enumerate(lines) if line.strip().lower() == wanted), None)

    start = heading(title)
    if start is None:
        order = [*TITLES.values(), NOTES]
        later = (heading(name) for name in order[order.index(title) + 1 :])
        start = next((i for i in later if i is not None), len(lines))
        before = [ending] if start and lines[start - 1].strip() else []
        after = [ending] if start < len(lines) else []
        lines[start:start] = [*before, f"## {title}{ending}", ending, *after]
        return start + len(before) + 2
    end = start + 1
    while end < len(lines) and not re.match(r"#{1,2} ", lines[end]):
        end += 1
    while not lines[end - 1].strip():
        end -= 1
    if not lines[end - 1].startswith(("- ", " ", "\t")):  # below the heading, or below prose
        lines.insert(end, ending)
        end += 1
    return end
