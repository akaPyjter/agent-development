import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, GateResult, Run
from agent_dev.stages.analysis.contract import AnalysisPass
from agent_dev.stages.base import (
    Ask,
    Assignment,
    Stage,
    StageContext,
    Turn,
    check_allowed_files,
    feature_brief,
)
from agent_dev.stages.challenges import disagreements
from agent_dev.stages.story.contract import Story
from agent_dev.stages.wording import vague
from agent_dev.target import project_files
from agent_dev.target.entries import MAX_QUOTE, MAX_TEXT
from agent_dev.target.evidence import address, plain
from agent_dev.target.project_files import (
    DESIGN,
    PRODUCT,
    SPEC,
    ProductChange,
    ProjectFiles,
    ProjectReport,
)

LOOKS = ("current", "refreshed")
MOCKUP_NAME = re.compile(r"[\w\-]+\.html")
TEST_ID = re.compile(r"[\w\-]+")
PROJECT_FILES = ("product", "design", "spec")
# the source of what the refreshed look changes in DESIGN.md: you decided it by choosing it
CHOSE_REFRESHED = "the user chose the refreshed look"
# What the sandbox of the panel blocks: a mockup has to show all of itself without it.
NOT_IN_A_MOCKUP = (
    ("a script", r"<script|<[^>]*\son\w+\s*="),
    ("a frame or a plugin", r"<(iframe|frame|object|embed)\b"),
    ("a linked file", r"<link\b(?![^>]*\bicon\b[^>]*\bdata:)|@import"),
    (
        "something from outside the file",
        r"(?<![\w-])src(set)?\s*=(?!\s*[\"']?\s*(data:|#))"
        r"|url\((?!\s*([\"']|&quot;|&#3[49];)?\s*(data:|#))",
    ),
)


class StoryStage(Stage):
    key = "story"
    role = "product_owner"
    reviewer = "story_reviewer"
    output_model = Story
    report_model = ProjectReport
    gate_id = "B2"
    document = "02-story.md"

    # --- the author and the reviewer ---

    def assignment(self, ctx: StageContext) -> Assignment:
        return Assignment(self.prompt() + "\n" + self.prompt("standard.md"), self.output_model)

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        parts = [
            feature_brief(ctx, PROJECT_FILES),
            f"The Analyst's assessment is in `{spec}/01-analysis.md`. Today is {date.today()}.",
        ]
        if previous := ctx.run.iterations.get(self.key):
            parts.append(f"Your previous version is in `{spec}/{self.document}`.")
            old = ctx.output(self.key, previous, Story)
            if old and old.sources:  # they are among its `known_pages`
                parts.append("Its sources:\n" + "\n".join(f"- {s.url}" for s in old.sources))
        if ctx.run.look:
            parts.append(
                f"The user chose the {ctx.run.look} look: keep it. Write the mockups directly into "
                f"`{spec}/mockups/`, and leave `refreshed` out."
            )
        else:
            current, refreshed = (f"`{spec}/mockups/{look}/`" for look in LOOKS)
            parts.append(
                f"Write every mockup twice, under the same file name: into {current} as the "
                f"application looks today, and into {refreshed} in the look you would propose."
            )
        return "\n\n".join(parts)

    def known_pages(self, ctx: StageContext) -> set[str]:
        """Also the sources of earlier versions: the gate checked them then."""
        known = super().known_pages(ctx)
        for number in range(1, ctx.run.iterations.get(self.key, 0) + 1):
            if old := ctx.output(self.key, number, Story):
                known |= {address(source.url) for source in old.sources}
        return known

    def review_prompt(self) -> str:
        return self.prompt("review.md") + "\n" + self.prompt("standard.md")

    def review_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"Review the story `{spec}/{self.document}` and its mockups in `{spec}/mockups/`. The "
            f"analysis that it builds on is `{spec}/01-analysis.md`."
        )
        return "\n\n".join([feature_brief(ctx, PROJECT_FILES), documents])

    # --- the gate ---

    def gate(self, ctx: StageContext, output: Story, gate: GateResult) -> None:
        ids = [criterion.id for criterion in output.criteria]
        numbered = all(re.fullmatch(r"AC-[1-9]\d*", i) for i in ids) and len(set(ids)) == len(ids)
        gate.add("criteria numbered AC-1, AC-2, ...", bool(ids) and numbered, ", ".join(ids))
        incomplete = [
            c.id
            for c in output.criteria
            if not (c.given.strip() and c.when.strip() and c.then.strip())
        ]
        gate.add("every criterion is Given/When/Then", not incomplete, ", ".join(incomplete))
        promises = [text for c in output.criteria for text in (c.given, c.when, c.then)]
        promises += [edge.expected for edge in output.edge_cases]
        promises += [line.text for line in output.spec]
        unclear = vague(promises)
        gate.add("criteria can be checked", not unclear, "; ".join(unclear))
        gate.add("says what is out of scope", bool(output.out_of_scope))
        _check_rules(ctx, gate, output)
        _check_mockups(ctx, gate, output)
        _check_afterwards(ctx, gate, output)
        self._check_sources(ctx, gate, output)
        if ctx.run.iterations.get(self.key) and ctx.run.feedback.get(self.key):
            gate.add("says what changed", bool(output.changes))
        check_allowed_files(ctx, gate, "product_owner", ctx.changes(self.document))
        if gate.passed and (removed := _remove_unlisted(ctx, output)):
            gate.notes.append(f"Mockups removed that the story does not list: {', '.join(removed)}")

    def _check_sources(self, ctx: StageContext, gate: GateResult, story: Story) -> None:
        """A source is a page that a search returned or that you named, not one from memory."""
        seen = set(ctx.run.progress.pages)
        unseen = [source.url for source in story.sources if address(source.url) not in seen]
        gate.add("every source was seen", not unseen, ", ".join(unseen))

    def outcome(self, ctx: StageContext, output: Story, gate: GateResult) -> Outcome:
        challenges = ctx.output(f"challenge-{self.key}", gate.iteration, Challenges)
        open_points = disagreements(challenges)
        intro = ["The Analyst and the Product Owner disagree here:"] if open_points else []
        two_looks = bool(output.mockups) and not ctx.run.look
        return Outcome("done", "\n".join([*intro, *open_points]), two_looks=two_looks)

    # --- PRODUCT.md, DESIGN.md and SPEC.md ---

    def keep(self, ctx: StageContext, output: Story, iteration: int, ask: Ask) -> str:
        """The Product Owner proposes the changes in a call of its own, and code writes them."""
        self.write(ctx, iteration)  # the agent reads the current document
        parts = _later_parts(ctx)
        proposed = ask(
            "product_files",
            "files",
            self.prompt("files.md"),
            self._files_task(ctx, output, parts),
            ProjectFiles,
            "keeps the project files",
        )
        ctx.store.save_output(ctx.run.id, f"files-{self.key}", iteration, proposed)

        pages = {address(source.url) for source in output.sources}
        words = ctx.user_words()
        plans = ctx.run.spec_dir  # DESIGN.md and SPEC.md say how the application is today
        report = ProjectReport()
        report.add(PRODUCT.update(ctx.clone, [*parts, *proposed.product], words, pages))
        report.add(DESIGN.update(ctx.clone, proposed.design, words, pages, plans=plans))
        report.add(SPEC.update(ctx.clone, proposed.spec, words, pages, plans=plans))
        ctx.store.save_output(ctx.run.id, f"knowledge-{self.key}", iteration, report)
        return report.summary()

    def _files_task(self, ctx: StageContext, story: Story, parts: list[ProductChange]) -> str:
        spec = ctx.run.spec_dir
        task = [
            feature_brief(ctx, PROJECT_FILES),
            f"The story is `{spec}/{self.document}`, the analysis `{spec}/01-analysis.md`, and the "
            f"mockups are in `{spec}/mockups/`.",
            project_files.state(ctx.clone),
        ]
        if parts:
            later = "\n".join(f"- {change.text}" for change in parts)
            intro = "The program adds these to the backlog by itself, leave them out:"
            task.append(f"{intro}\n{later}")
        if story.ideas:
            ideas = "\n".join(f"- {idea}" for idea in story.ideas)
            task.append(f"Ideas of the story that may belong in the backlog:\n{ideas}")
        if story.sources:
            pages = "\n".join(f"- {s.url}: {s.takeaway}" for s in story.sources)
            task.append(f"Pages of the web that you may name as a source:\n{pages}")
        if feedback := ctx.run.feedback.get(self.key):
            task.append(f"The story was sent back with this, which the files follow:\n\n{feedback}")
        if story.refreshed and not ctx.run.look:
            task.append(
                "The story offers a refreshed look. What it would change in DESIGN.md goes into "
                "`refreshed_design`. It can also change an entry that you add to `design` now: the "
                "program numbers those on from the highest number, in the order of your list."
            )
        return "\n\n".join(task)

    def settle(self, ctx: StageContext, iteration: int, look: str) -> None:
        """You approved the story. With two looks, the chosen mockups become the mockups."""
        mockups = ctx.spec / "mockups"
        if not look or not (mockups / look).is_dir():
            return  # there was nothing to choose, or a worker that was stopped has done it
        for path in sorted((mockups / look).iterdir()):
            path.replace(mockups / path.name)
        for folder in LOOKS:
            shutil.rmtree(mockups / folder, ignore_errors=True)
        proposed = ctx.output(f"files-{self.key}", iteration, ProjectFiles)
        report = ProjectReport()
        if look == "refreshed" and proposed:
            changes = proposed.refreshed_design
            report.add(DESIGN.update(ctx.clone, changes, decided=CHOSE_REFRESHED))
        ctx.store.save_output(ctx.run.id, f"look-{self.key}", iteration, report)

    # --- the document ---

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        story = turns[-1].output
        # which folders under mockups/ hold the files: none once a look is chosen
        folders = [""] if ctx.run.look else [f"{look}/" for look in LOOKS]
        proposed = ctx.output(f"files-{self.key}", turns[-1].number, ProjectFiles)
        waiting = proposed.refreshed_design if proposed and story.refreshed else []
        return {
            "folders": folders,
            "waiting": [] if ctx.run.look else waiting,
            "project": ProjectReport.together([self._written(ctx, turn) for turn in turns]),
        }

    def _written(self, ctx: StageContext, turn: Turn) -> ProjectReport:
        """What came of the project files in a turn, and by the look that you chose after it."""
        chosen = ctx.output(f"look-{self.key}", turn.number, ProjectReport)
        reports = [report for report in (turn.knowledge, chosen) if report]
        return ProjectReport(files=[file for report in reports for file in report.files])


def _mockup_paths(run: Run, story: Story) -> list[str]:
    """Where the mockups of a story are, under mockups/: both looks, or the chosen one."""
    names = [name for name in story.mockups if MOCKUP_NAME.fullmatch(name)]
    return names if run.look else [f"{look}/{name}" for look in LOOKS for name in names]


def _remove_unlisted(ctx: StageContext, story: Story) -> list[str]:
    """Remove mockups that the story does not list, above all those of an earlier version.

    Returns their paths under mockups/. The author cannot delete a file itself.
    """
    mockups, removed = ctx.spec / "mockups", []
    wanted = {path.lower() for path in _mockup_paths(ctx.run, story)}
    for path in sorted(mockups.rglob("*"), reverse=True):  # the files before their folder
        name = path.relative_to(mockups).as_posix()
        if path.is_file() and name.lower() not in wanted:
            path.unlink()
            removed.append(name)
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return sorted(removed)


def _later_parts(ctx: StageContext) -> list[ProductChange]:
    """The Analyst split the idea: what comes after this story goes into the backlog."""
    analysis = ctx.latest("analysis", AnalysisPass).analysis
    if analysis.verdict != "too_big":
        return []
    known = {plain(entry.text).lower() for entry in PRODUCT.read(ctx.clone)}
    return [
        ProductChange(
            action="add",
            section="backlog",
            text=part[:MAX_TEXT],
            source="code",
            file=f"{ctx.run.spec_dir}/01-analysis.md",
            quote=part[:MAX_QUOTE],
            why="a later part of an idea that was split",
        )
        for part in analysis.split[1:]
        if plain(part[:MAX_TEXT]).lower() not in known
    ]


def _check_rules(ctx: StageContext, gate: GateResult, story: Story) -> None:
    """Nothing the Analyst found out may get lost: rule -> criterion -> step -> test."""
    wanted = {rule.id for rule in ctx.latest("analysis", AnalysisPass).analysis.story.rules}
    covered = {rule for criterion in story.criteria for rule in criterion.rules}
    left_out = {item.rule for item in story.left_out if item.reason.strip()}
    missing = sorted(wanted - covered - left_out)
    gate.add("every rule of the analysis has a criterion", not missing, ", ".join(missing))
    unknown = sorted((covered | left_out) - wanted)
    gate.add("no unknown rules", not unknown, ", ".join(unknown))


def _check_mockups(ctx: StageContext, gate: GateResult, story: Story) -> None:
    without = [e.name for e in story.ui_elements if e.mockup not in story.mockups]
    gate.add("every UI element has a mockup", not without, ", ".join(without))
    unnamed = [e.name for e in story.ui_elements if not TEST_ID.fullmatch(e.testid)]
    gate.add("every UI element has a data-testid", not unnamed, ", ".join(unnamed))

    odd = [name for name in story.mockups if not MOCKUP_NAME.fullmatch(name)]
    hint = "the file name alone, such as list.html: letters, digits, - and _"
    detail = f"{', '.join(odd)} ({hint})" if odd else ""
    gate.add("mockups are listed by their file names", not odd, detail)

    pages: dict[str, str] = {}  # path under mockups/ -> its HTML
    missing = []
    for name in _mockup_paths(ctx.run, story):
        path: Path = ctx.spec / "mockups" / name
        if path.is_file():
            pages[name] = path.read_text(encoding="utf-8", errors="replace")
        else:
            missing.append(name)
    gate.add("mockup files exist", not missing, ", ".join(missing))

    absent = [
        f"{element.testid} in {name}"
        for element in story.ui_elements
        for name, html in pages.items()
        if name.rpartition("/")[2] == element.mockup
        and not re.search(rf"data-testid\s*=\s*[\"']?{re.escape(element.testid)}(?![\w-])", html)
    ]
    gate.add("every data-testid is in its mockups", not absent, ", ".join(absent))
    blocked = [
        f"{name}: {what}"
        for name, html in pages.items()
        for what, pattern in NOT_IN_A_MOCKUP
        if re.search(pattern, html, re.IGNORECASE)
    ]
    gate.add("mockups show everything by themselves", not blocked, ", ".join(blocked))
    if story.mockups and not ctx.run.look:
        gate.add("describes the refreshed look", story.refreshed is not None)


def _check_afterwards(ctx: StageContext, gate: GateResult, story: Story) -> None:
    """What SPEC.md will say, and which backlog entry is done, once the feature is built."""
    ids = {criterion.id for criterion in story.criteria}
    unknown = sorted({c for line in story.spec for c in line.criteria if c not in ids})
    said = bool(story.spec) and not unknown
    gate.add("says how the application behaves afterwards", said, ", ".join(unknown))
    nowhere = [line.text for line in story.spec if not SPEC.heading(line.area)]
    gate.add("every line for SPEC.md names its area", not nowhere, "; ".join(nowhere))
    held = {entry.id for entry in SPEC.read(ctx.clone)}
    gone = [line.replaces for line in story.spec if line.replaces and line.replaces not in held]
    gate.add("replaces only what SPEC.md holds", not gone, ", ".join(gone))
    if story.backlog_item:
        entries = PRODUCT.read(ctx.clone)
        backlog = {entry.id for entry in entries if entry.section.lower() == "backlog"}
        ok = story.backlog_item in backlog
        gate.add("builds a backlog entry that exists", ok, story.backlog_item)
