"""`KNOWLEDGE_BASE.md` in the root of the target repository: what its code does not say by itself.

Agents read the file and propose changes; only the program writes it. Every fact is one numbered
entry with a source that was checked, see `entries.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, Field

from agent_dev.target.entries import MAX_TEXT, NOTES, Entry, EntryFile, FileReport

FILE_NAME = "KNOWLEDGE_BASE.md"
MAX_ENTRIES = 60  # every agent reads the whole file

Section = Literal["purpose", "terms", "rules", "decisions", "limits", "pitfalls"]
TITLES: dict[str, str] = dict(
    zip(
        get_args(Section),
        ("Purpose and users", "Terms", "Business rules", "Decisions", "Limits", "Pitfalls"),
        strict=True,
    )
)
NEW_FILE = f"""# Knowledge base

What the code of this application does not say by itself: who it is for, what its words mean, the
rules it follows, what was decided and why. The Analyst of agent-dev keeps the numbered entries up
to date, and each of them names its source. Your own notes belong under "{NOTES}": they are read
and never changed.

## {NOTES}
"""

FILE = EntryFile(FILE_NAME, "K", NEW_FILE, TITLES, MAX_ENTRIES)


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


class KnowledgeReport(FileReport):
    """What came of the proposed changes."""

    file: str = FILE_NAME


def is_knowledge_base(path: str) -> bool:
    return FILE.is_it(path)


def find(repo: Path) -> Path | None:
    return FILE.find(repo)


def entries(text: str) -> list[Entry]:
    return FILE.entries(text)


def outdated(repo: Path) -> list[Entry]:
    return FILE.outdated(repo)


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
    if not find(repo):
        return (
            f"There is no {FILE_NAME} yet. The facts you return create it, so lay its foundation "
            "in up to ten entries: what the application is for, who uses it, its central terms, "
            "and the rules and limits that somebody new would get wrong."
        )
    return FILE.state(repo)


def update(repo: Path, changes: list[KnowledgeChange], user_words: str) -> KnowledgeReport:
    """Apply the changes whose source checks out. The others are reported, not written."""
    return KnowledgeReport(**FILE.update(repo, changes, user_words).model_dump())
