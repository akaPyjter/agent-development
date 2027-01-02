"""Files of numbered entries in the root of a target repository.

Agents propose the entries and only this module writes them. Every entry is one fact with its
source: a quote from a file, words of the user, a page of the web, a proposal of its author, which
says so, or a decision that the user took. A change touches its own entry and nothing else, so
whatever people write into the file stays as it is.

A change is any object with `action`, `id`, `section`, `text`, `source`, `file`, `quote` and `why`,
and possibly `url` and `before`.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agent_dev.target.evidence import address, inside, is_quoted, plain

MAX_TEXT = 300
MAX_QUOTE = 160
MAX_TITLE = 60  # of a section that the author names itself
NOTES = "Notes"
PROPOSED = "proposed by the "  # followed by the role that keeps the file
CODE_SOURCE = re.compile(r'^\s+Source: `([^`]+)`, "(.*)"$')


class FileReport(BaseModel):
    """What came of the proposed changes to one file."""

    file: str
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
    section: str = ""  # the heading it stands under
    proposed: bool = False  # its author's own proposal, with nothing to prove it


class EntryFile:
    def __init__(
        self,
        name: str,
        prefix: str,
        new_file: str,
        sections: dict[str, str] | None,  # key -> heading, in their order. None: named freely
        max_entries: int,
        max_new: int = 0,  # at most this many when the file is created. 0: no limit of its own
        moves_need_source: bool = False,  # the section is a part of what an entry says
        author: str = "Product Owner",  # who proposes what nothing proves
        aliases: tuple[str, ...] = (),  # other names under which a repository may keep it
    ) -> None:
        self.name, self.prefix, self.new_file = name, prefix, new_file
        self.sections = sections
        self.max_entries, self.max_new = max_entries, max_new
        self.moves_need_source = moves_need_source
        self.author, self.names = author, (name, *aliases)
        self._entry = re.compile(rf"^- \*\*({prefix}-\d+)\*\* (.*)$")

    # --- reading ---

    def is_it(self, path: str) -> bool:
        return path.lower() in (name.lower() for name in self.names)

    def find(self, repo: Path) -> Path | None:
        """The file, however its name is written: SPEC.md, spec.md, ... Its own name wins over
        another one that it may have."""
        order = [name.lower() for name in self.names]
        matches = [path for path in repo.iterdir() if self.is_it(path.name) and path.is_file()]
        return min(matches, key=lambda path: order.index(path.name.lower()), default=None)

    def entries(self, text: str) -> list[Entry]:
        lines = [line.rstrip("\r") for line in text.split("\n")]
        found, section, code = [], "", _in_code(lines)
        for number, line in enumerate(lines):
            if number in code:
                continue
            if heading := re.match(r"(#{1,2}) +(.*)", line):
                section = heading[2].strip() if heading[1] == "##" else ""
            if not (match := self._entry.match(line)):
                continue
            end = number + 1
            while end < len(lines) and lines[end].startswith((" ", "\t")) and lines[end].strip():
                end += 1
            words, file, quote, proposed = [match[2]], "", "", False
            for more in lines[number + 1 : end]:
                if source := CODE_SOURCE.match(more):
                    file, quote = source.groups()
                elif more.lstrip().startswith("Source:"):
                    # also when another role wrote it, or a person who keeps the habit
                    proposed = more.lstrip().startswith(f"Source: {PROPOSED}")
                else:
                    words.append(more.strip())
            place = (number, end)
            found.append(Entry(match[1], " ".join(words), file, quote, place, section, proposed))
        return found

    def read(self, repo: Path) -> list[Entry]:
        if not (path := self.find(repo)):
            return []
        return self.entries(path.read_bytes().decode("utf-8", errors="replace"))

    def outdated(self, repo: Path) -> list[Entry]:
        """Entries whose source is not in the code any more."""
        known = self.read(repo)
        return [e for e in known if e.file and not is_quoted(repo, e.file, e.quote)]

    def state(self, repo: Path) -> str:
        """For the agent that keeps the file: what is there and what needs attention."""
        if not (path := self.find(repo)):
            return f"There is no {self.name} yet."
        count = len(self.read(repo))
        text = f"`{path.name}` has {count} of at most {self.max_entries} numbered entries."
        if old := self.outdated(repo):
            numbers = ", ".join(entry.id for entry in old)
            text += (
                " The source of these is not in the code any more, so correct or remove each of "
                f"them: {numbers}."
            )
        return text

    # --- writing ---

    def update(
        self,
        repo: Path,
        changes: Sequence[Any],
        user_words: str = "",
        pages: Collection[str] = (),
        decided: str = "",
        plans: str = "",
        not_proof: str = "",
    ) -> FileReport:
        """Apply the changes whose source checks out. The others are reported, not written.

        `pages` are the web addresses that may be named as a source, in the form of `address`.
        `decided` names a decision of the user that these changes follow from: then it is their
        source, and they may change what has another one.
        `plans` is given when the entries say how the application is today. It is the folder of
        this run, whose story and mockups say how it is going to be: they are no proof then, and
        neither is a page or a proposal.
        `not_proof` names that folder for entries that are rules: a page and a proposal are fine
        there, a quote from the run's own documents is not.
        """
        path = self.find(repo)
        report = FileReport(file=path.name if path else self.name)
        if not changes:
            return report
        text = _text(path) if path else self.new_file
        if text is None:
            report.refused = [f"{report.file} is not UTF-8 text, so nothing was changed"]
            return report
        ending = "\r" if "\r\n" in text else ""
        known = {entry.id for entry in self.entries(text)}
        highest = max((int(number.split("-")[1]) for number in known), default=0)
        added = 0
        for change in changes:
            if change.action == "add":
                # An author may name an entry that it adds by the number it will get. So one that is
                # left out keeps its number, and so does one that was removed a moment ago.
                highest += 1
            seen = set(pages) - {""}
            unproven = plans or not_proof
            problem = self._problem(
                repo, text, change, user_words, seen, decided, bool(plans), unproven
            )
            if change.action != "add" and change.id not in known:
                problem = "there is no such entry"  # nor may it be one that was added just now
            full = self.max_new and added >= self.max_new
            if not problem and not path and change.action == "add" and full:
                problem = f"a new file gets at most {self.max_new} entries"
            if problem:
                report.refused.append(f"{change.action} {change.id or change.text}: {problem}")
                continue
            if change.action == "add":
                added += 1
            lines = text.split("\n")
            new_number = f"{self.prefix}-{highest}"
            report.applied.append(self._apply(repo, lines, change, new_number, ending, decided))
            text = "\n".join(lines)
        if report.applied:
            if not text.endswith("\n"):
                text += f"{ending}\n"
            (path or repo / self.name).write_bytes(text.encode("utf-8"))
            report.created = path is None
        return report

    def drop(self, repo: Path, number: str, why: str) -> FileReport:
        """The program removes an entry by itself, for example a backlog item that is delivered."""
        path = self.find(repo)
        report = FileReport(file=path.name if path else self.name)
        text = _text(path) if path else self.new_file
        if text is None:
            report.refused = [f"remove {number}: {report.file} is not UTF-8 text"]
            return report
        entry = next((e for e in self.entries(text) if e.id == number), None)
        if not entry:
            report.refused = [f"remove {number}: there is no such entry"]
            return report
        lines = text.split("\n")
        _cut(lines, entry.lines)
        path.write_bytes("\n".join(lines).encode("utf-8"))
        report.applied = [f"removed {number}: {entry.text} Why: {why}"]
        return report

    def heading(self, section: str | None) -> str:
        """The heading that a change names by its `section`, or an empty string."""
        if self.sections is not None:
            return self.sections.get(section or "", "")
        title = " ".join((section or "").replace("#", " ").split())[:MAX_TITLE].rstrip()
        return "" if title.lower() == NOTES.lower() else title

    def _place(self, change: Any, old: Entry) -> str:
        """The heading an entry stands under after an update."""
        title = self.heading(change.section)
        ours = [heading.lower() for heading in (self.sections or {}).values()]
        renamed = bool(old.section and ours) and old.section.lower() not in ours
        if not title or (renamed and change.text.strip()):
            return old.section  # under a heading that people translated, a new text moves nothing
        return title

    def _problem(
        self,
        repo: Path,
        text: str,
        change: Any,
        user_words: str,
        pages: set[str],
        decided: str,
        today: bool,
        plans: str,
    ) -> str:
        """Why a change cannot be made, or an empty string."""
        known = {entry.id: entry for entry in self.entries(text)}
        if change.action != "add" and change.id not in known:
            return "there is no such entry"
        old = known.get(change.id)
        if change.action == "add":
            if not change.text.strip():
                return "it has no text"
            if not self.heading(change.section):
                return "it names no section"
            if len(known) >= self.max_entries:
                return f"the file is full ({self.max_entries} entries)"
            for entry in known.values():
                if plain(entry.text).lower() == plain(change.text).lower():
                    return f"{entry.id} says the same"
        elif change.action == "update" and not change.text.strip():
            moves = self._place(change, old).lower() != old.section.lower()
            if not moves and not getattr(change, "before", ""):
                return "it has no text"
            if not (moves and self.moves_need_source):
                return ""  # the order is the author's to decide
        elif change.action == "remove":
            if old.proposed or (old.file and not is_quoted(repo, old.file, old.quote)):
                return ""  # its author withdraws it, or what proved it is gone
        if decided:
            return ""
        if today and change.source not in ("code", "user"):
            return "only the code or the user can say how the application is today"
        if change.source == "own":
            if change.action == "add" or (change.action == "update" and old.proposed):
                return ""
            return "a proposal cannot change or remove an entry that has a source"
        if change.source == "user":
            proven = bool(plain(change.quote)) and plain(change.quote) in plain(user_words)
            return "" if proven else "the user did not say what it quotes"
        if change.source == "web":
            url = getattr(change, "url", "")
            return "" if address(url) in pages else f"nobody saw the page {url or '(none)'}"
        if plans and (inside(repo, change.file) or "").lower().startswith(f"{plans}/".lower()):
            return f"{change.file} says how it is going to be, not how it is today"
        if is_quoted(repo, change.file, change.quote):
            return ""
        return f"the quote is not in {change.file or 'a file'}"

    def _entry_lines(
        self, repo: Path, number: str, fact: str, change: Any, decided: str
    ) -> list[str]:
        first = f"- **{number}** {fact}"
        if decided:
            return [first, f"  Source: {decided}, {date.today()}"]
        if change.source == "own":
            return [first, f"  Source: {PROPOSED}{self.author}, {date.today()}"]
        if change.source == "user":
            place = f"user, {date.today()}"
        elif change.source == "web":
            place = f"{change.url.strip()}, {date.today()}"
        else:
            place = f"`{inside(repo, change.file)}`"
        quote = " ".join(change.quote.split())[:MAX_QUOTE].rstrip()
        return [first, f'  Source: {place}, "{quote}"']

    def _apply(
        self, repo: Path, lines: list[str], change: Any, new_number: str, ending: str, decided: str
    ) -> str:
        """Make one change in the lines of the file. Returns what was done, for the documents."""
        known = {entry.id: entry for entry in self.entries("\n".join(lines))}
        fact = " ".join(change.text.split())
        before = getattr(change, "before", "")
        if change.action == "remove":
            old = known[change.id]
            _cut(lines, old.lines)
            return f"removed {change.id}: {old.text} Why: {change.why}"

        number = new_number if change.action == "add" else change.id
        old = known.get(number) if change.action == "update" else None
        title = self._place(change, old) if old else self.heading(change.section)
        moves = old is not None and title.lower() != old.section.lower()
        proven = moves and self.moves_need_source and change.source != "own"
        words = fact or (old.text if proven else "")
        entry = self._entry_lines(repo, number, words, change, decided)
        written = [line + ending for line in entry]
        if old:
            start, end = old.lines
            if not words:  # only its place changes, so its words and source stay
                written = lines[start:end]
            if not moves and before in ("", number):
                lines[start:end] = written
                return f"changed {number}: {fact}" if fact else f"left {number} where it is"
            _cut(lines, old.lines)
            known = {entry.id: entry for entry in self.entries("\n".join(lines))}

        ahead = known.get(before)
        if ahead and ahead.section.lower() == title.lower():
            position = ahead.lines[0]
        else:
            position, ahead = self._end_of_section(lines, title, ending), None
        lines[position:position] = written
        where = f", before {before}" if ahead else ""
        if not old:
            return f"added {number} to {title}{where}: {fact}"
        if fact:
            return f"changed {number}, now in {title}{where}: {fact}"
        return f"moved {number} to {title}{where}"

    def _end_of_section(self, lines: list[str], title: str, ending: str) -> int:
        """Where the next entry of a section goes. Adds the section when it is missing."""
        code = _in_code(lines)

        def heading(name: str) -> int | None:
            wanted = f"## {name}".lower()
            places = (i for i, line in enumerate(lines) if line.strip().lower() == wanted)
            return next((i for i in places if i not in code), None)

        start = heading(title)
        if start is None:
            order = [*(self.sections or {}).values(), NOTES]
            following = order[order.index(title) + 1 :] if title in order else [NOTES]
            later = (heading(name) for name in following)
            start = next((i for i in later if i is not None), len(lines))
            before = [ending] if start and lines[start - 1].strip() else []
            after = [ending] if start < len(lines) else []
            lines[start:start] = [*before, f"## {title}{ending}", ending, *after]
            return start + len(before) + 2
        end = start + 1
        while end < len(lines) and (end in code or not re.match(r"#{1,2} ", lines[end])):
            end += 1
        while not lines[end - 1].strip():
            end -= 1
        if not lines[end - 1].startswith(("- ", " ", "\t")):  # below the heading, or below prose
            lines.insert(end, ending)
            end += 1
        return end


def _text(path: Path) -> str | None:
    """What is in the file, or None when it is not UTF-8: then nothing may be written into it."""
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def _in_code(lines: list[str]) -> set[int]:
    """The lines of fenced code blocks: what looks like a heading or an entry there is none."""
    found: set[int] = set()
    start, fence = 0, ""
    for number, line in enumerate(lines):
        mark = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line.rstrip("\r"))
        if mark and not fence and not (mark[1][0] == "`" and "`" in mark[2]):
            start, fence = number, mark[1]
        elif mark and fence and mark[1].startswith(fence) and not mark[2].strip():
            found |= set(range(start, number + 1))
            fence = ""
    return found  # one that is never closed does not count, or every entry below it were lost


def _cut(lines: list[str], place: tuple[int, int]) -> None:
    start, end = place
    del lines[start:end]
    if 0 < start < len(lines) and not (lines[start - 1].strip() or lines[start].strip()):
        del lines[start]  # one empty line is enough where the entry was
