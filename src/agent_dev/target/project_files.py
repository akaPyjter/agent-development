"""PRODUCT.md, DESIGN.md, SPEC.md, ARCHITECTURE.md and CODE_STANDARDS.md in the root of the target
repository.

The Product Owner keeps the first three, the Architect the last two. Like the knowledge base they
hold numbered entries with a source that was checked, see `entries.py`. The field descriptions are
part of the prompt.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agent_dev.target.entries import MAX_TEXT, NOTES, EntryFile, FileReport

MAX_NEW = 25  # a new file gets its foundation, not everything there is to say

_NOTE = f'Your own notes belong under "{NOTES}": they are read and never changed.'

PRODUCT = EntryFile(
    "PRODUCT.md",
    "P",
    f"""# Product

What this product is for, what comes next and what was turned down. The Product Owner of agent-dev
keeps the numbered entries, and each of them names its source. The backlog is in order of priority.
{_NOTE}

## {NOTES}
""",
    {"goal": "Goal", "backlog": "Backlog", "not_planned": "Not planned"},
    max_entries=40,
    max_new=MAX_NEW,
    moves_need_source=True,
)

DESIGN = EntryFile(
    "DESIGN.md",
    "D",
    f"""# Design

How the application looks, so that every new screen fits. The Product Owner of agent-dev keeps the
numbered entries, and each of them names its source.
{_NOTE}

## {NOTES}
""",
    {  # the sections of the DESIGN.md format of Google Labs, in its order
        "overview": "Overview",
        "colors": "Colors",
        "typography": "Typography",
        "layout": "Layout",
        "elevation": "Elevation & Depth",
        "shapes": "Shapes",
        "motion": "Motion",
        "voice": "Voice & Content Strategy",
        "components": "Components",
        "dos": "Do's and Don'ts",
    },
    max_entries=40,
    max_new=MAX_NEW,
)

SPEC = EntryFile(
    "SPEC.md",
    "S",
    f"""# Specification

How the application behaves today, area by area. The entries are numbered, and each of them names
the code or the test that shows it. The Product Owner of agent-dev describes what is there, and the
program adds what a feature changes once its tests pass.
{_NOTE}

## {NOTES}
""",
    None,  # the areas of the application, named by the Product Owner
    max_entries=100,
    max_new=MAX_NEW,
)

ARCHITECTURE = EntryFile(
    "ARCHITECTURE.md",
    "A",
    f"""# Architecture

What holds the system together and keeps it safe: where trust ends, what every change follows and
how much it is built for. The Architect of agent-dev keeps the numbered entries, and each of them
names its source. The program adds a protection once a test proves it.
{_NOTE}

## {NOTES}
""",
    {"boundaries": "Trust boundaries", "rules": "Rules", "limits": "Limits"},
    max_entries=40,
    max_new=MAX_NEW,
    author="Architect",
)

STANDARDS = EntryFile(
    "CODE_STANDARDS.md",
    "C",
    f"""# Code standards

How code is written in this repository, so that a change looks like the code around it. The
Architect of agent-dev keeps the numbered entries, and each of them names its source. What a linter
or formatter checks is not repeated here, and what holds the system together is in ARCHITECTURE.md.
{_NOTE}

## {NOTES}
""",
    {
        "structure": "Structure",
        "reuse": "Reuse",
        "naming": "Naming",
        "errors": "Errors and logging",
        "tests": "Tests",
        "comments": "Comments",
        "dependencies": "Dependencies",
    },
    max_entries=40,
    max_new=20,
    author="Architect",
    aliases=(  # a repository that keeps such a file gets no second one
        "CODING_STANDARDS.md",
        "CODE-STANDARDS.md",
        "CODING-STANDARDS.md",
        "CODE_GUIDELINES.md",
        "CODING_GUIDELINES.md",
        "CODING_CONVENTIONS.md",
        "CONVENTIONS.md",
    ),
)

PRODUCT_OWNER_FILES = (PRODUCT, DESIGN, SPEC)
FILES = {
    "product": PRODUCT,
    "design": DESIGN,
    "spec": SPEC,
    "architecture": ARCHITECTURE,
    "standards": STANDARDS,
}
_POINTERS = {
    "product": "says what the product is for, what comes next and what was turned down",
    "design": "says how the application looks: whatever people see follows it",
    "spec": "says how the application behaves today, area by area",
    "architecture": "says where trust ends, what every change follows and what the system is built "
    "for",
    "standards": "says how code is written here",
}


class _Change(BaseModel):
    """One change to one of the files. An entry is one fact."""

    action: Literal["add", "update", "remove"]
    id: str = Field("", description="update, remove: the number of the entry, for example P-3.")
    text: str = Field(
        "",
        max_length=MAX_TEXT,
        description="add, update: the fact in one or two plain sentences that make sense alone. "
        "update: empty to only move the entry.",
    )
    file: str = Field("", description="source code: path of the file, relative to the repository.")
    quote: str = Field(
        "",
        description="source code or user: the exact words that prove it, copied. source web: what "
        "you took from the page.",
    )
    why: str = Field(description="What a later feature would get wrong without it, or why it goes.")


class ProductChange(_Change):
    section: Literal["goal", "backlog", "not_planned"] | None = Field(
        None,
        description="add: goal (what the product is for, and for whom), backlog (what comes next, "
        "one user need per entry), not_planned (what was turned down, and why). update: the one it "
        "moves to. That needs a source, unless the entry is a proposal.",
    )
    before: str = Field(
        "", description="backlog: the number of the entry it goes in front of. Empty: at the end."
    )
    source: Literal["code", "user", "web", "own"] = Field(
        "own",
        description="code: a quote from a file of the repository. user: a quote from the request, "
        "an answer or a comment. web: a page that the story lists in its sources. own: your "
        "proposal, with nothing to prove it.",
    )
    url: str = Field("", description="source web: the address of the page.")


class DesignChange(_Change):
    section: (
        Literal[
            "overview",
            "colors",
            "typography",
            "layout",
            "elevation",
            "shapes",
            "motion",
            "voice",
            "components",
            "dos",
        ]
        | None
    ) = Field(None, description="add: the part of the design it belongs to.")
    source: Literal["code", "user", "web", "own"] = Field(
        "code",
        description="code: a quote from a file of the repository. user: a quote from the request, "
        "an answer or a comment. web: a page that the story lists in its sources. own: your "
        "proposal. web and own only for the refreshed look.",
    )
    url: str = Field("", description="source web: the address of the page.")


class SpecChange(_Change):
    section: str = Field(
        "",
        description="add: the area of the application it belongs to, such as 'Task list'. Use an "
        "existing heading when one fits.",
    )
    source: Literal["code", "user"] = Field(
        "code",
        description="code: a quote from a file that shows the behaviour. user: a quote from the "
        "request or an answer about how it behaves today.",
    )


class ArchitectureChange(_Change):
    section: Literal["boundaries", "rules", "limits"] | None = Field(
        None,
        description="add: boundaries (where a value or a caller stops being trusted), rules (what "
        "every change has to follow), limits (how much it is built for, as numbers).",
    )
    source: Literal["code", "user"] = Field(
        "code",
        description="code: a quote from a file that shows it. user: a quote from the request or an "
        "answer.",
    )


class StandardsChange(_Change):
    section: (
        Literal[
            "structure",
            "reuse",
            "naming",
            "errors",
            "tests",
            "comments",
            "dependencies",
        ]
        | None
    ) = Field(None, description="add: the part it belongs to.")
    source: Literal["code", "user", "web", "own"] = Field(
        "code",
        description="code: a quote from a file that shows the convention. user: a quote from the "
        "request, an answer or a comment. web: a page that you opened. own: your proposal, for "
        "what the repository does not decide yet.",
    )
    url: str = Field("", description="source web: the address of the page.")


class StandardsKeeping(BaseModel):
    """What the Architect returns when it keeps CODE_STANDARDS.md."""

    standards: list[StandardsChange] = Field(
        [], description="Changes to CODE_STANDARDS.md. An empty list is a good answer."
    )


class ProjectFiles(BaseModel):
    """What the Product Owner returns when it keeps the files."""

    product: list[ProductChange] = Field([], description="Changes to PRODUCT.md. Often none.")
    design: list[DesignChange] = Field(
        [], description="Changes to DESIGN.md: how the application looks today. Often none."
    )
    spec: list[SpecChange] = Field(
        [], description="Changes to SPEC.md: how the application behaves today. Often none."
    )
    refreshed_design: list[DesignChange] = Field(
        [],
        description="Changes to DESIGN.md that hold only if the user chooses the refreshed look. "
        "Only when the story offers one.",
    )


class ProjectReport(BaseModel):
    """What came of the changes to the files, one report for each that was touched."""

    files: list[FileReport] = []

    def add(self, report: FileReport) -> None:
        if report.applied or report.refused:
            self.files.append(report)

    @classmethod
    def together(cls, turns: Sequence[ProjectReport | None]) -> ProjectReport:
        """All that the turns of a stage wrote. What was left out counts for the last turn only.

        One turn may report about a file more than once.
        """
        merged: dict[str, FileReport] = {}
        for number, report in enumerate(turns, 1):
            for file in report.files if report else []:
                kept = merged.setdefault(file.file, FileReport(file=file.file))
                kept.created = kept.created or file.created
                kept.applied += file.applied
                if number == len(turns):
                    kept.refused += file.refused
        return cls(files=[file for file in merged.values() if file.applied or file.refused])

    def summary(self) -> str:
        return ", ".join(
            f"{r.file}: {len(r.applied)} change(s), {len(r.refused)} left out" for r in self.files
        )


def is_project_file(path: str) -> bool:
    return any(entry_file.is_it(path) for entry_file in FILES.values())


def pointers(repo: Path, keys: Sequence[str]) -> list[str]:
    """For an agent: which of the files exist and are its concern."""
    found = ((key, FILES[key].find(repo)) for key in keys)
    return [f"`{path.name}` {_POINTERS[key]}. Read it." for key, path in found if path]


def state(repo: Path) -> str:
    """For the agent that keeps the files: what is there and what needs attention."""
    return "\n".join(f"- {entry_file.state(repo)}" for entry_file in PRODUCT_OWNER_FILES)
