import re
from collections.abc import Collection
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, GateResult, Review
from agent_dev.stages.base import (
    Ask,
    Assignment,
    Stage,
    StageContext,
    Turn,
    check_read_only,
    check_sources,
    feature_brief,
    is_proven,
)
from agent_dev.stages.challenges import disagreements
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.stages.wording import CLAIMS, vague
from agent_dev.target import packages
from agent_dev.target.entries import MAX_QUOTE, MAX_TEXT, FileReport
from agent_dev.target.evidence import address, inside, is_quoted, plain
from agent_dev.target.project_files import (
    ARCHITECTURE,
    PRODUCT,
    STANDARDS,
    ArchitectureChange,
    ProductChange,
    ProjectReport,
    StandardsChange,
    StandardsKeeping,
)

PROJECT_FILES = ("spec", "design", "architecture", "standards")
CODE_RULES = Path(__file__).parent.parent / "_shared" / "code.md"


class TechDesignStage(Stage):
    key = "tech_design"
    role = "architect"
    reviewer = "design_reviewer"
    challenger = "design_attacker"
    output_model = TechDesign
    report_model = ProjectReport
    gate_id = "B4"
    document = "03-tech-design.md"

    # --- the author, its attacker and its reviewer ---

    def assignment(self, ctx: StageContext) -> Assignment:
        prompts = (self.prompt(), self.prompt("standard.md"), self.prompt("security.md"))
        return Assignment("\n".join(prompts), self.output_model)

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        parts = [
            feature_brief(ctx, PROJECT_FILES),
            f"The approved story is `{spec}/02-story.md`. The analysis is "
            f"`{spec}/01-analysis.md`. Today is {date.today()}.",
            ARCHITECTURE.state(ctx.clone),
            STANDARDS.state(ctx.clone),
        ]
        if previous := ctx.run.iterations.get(self.key):
            parts.append(f"Your previous design is in `{spec}/{self.document}`.")
            old = ctx.output(self.key, previous, TechDesign)
            if old and old.sources:  # they are among its `known_pages`
                parts.append("Its sources:\n" + "\n".join(f"- {s.url}" for s in old.sources))
        return "\n\n".join(parts)

    def known_pages(self, ctx: StageContext) -> set[str]:
        """Also the sources of the story and of earlier designs: a gate checked them then."""
        known = super().known_pages(ctx)
        runs = ctx.run.iterations
        earlier = [ctx.output("story", runs.get("story", 0), Story)]
        earlier += [
            ctx.output(self.key, n, TechDesign) for n in range(1, runs.get(self.key, 0) + 1)
        ]
        return known | {address(source.url) for old in earlier if old for source in old.sources}

    def wants_challenge(self, output: TechDesign) -> bool:
        return output.verdict == "ready"

    def challenge_prompt(self) -> str:
        return self.prompt("challenge.md") + "\n" + self.prompt("security.md")

    def challenge_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"The design to attack is `{spec}/{self.document}`, the story that it builds is "
            f"`{spec}/02-story.md`."
        )
        return "\n\n".join([feature_brief(ctx, PROJECT_FILES), documents])

    def wants_review(self, output: TechDesign) -> bool:
        return output.verdict == "ready"

    def review_prompt(self) -> str:
        return self.prompt("review.md") + "\n" + self.prompt("standard.md")

    def review_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"Review the design `{spec}/{self.document}`. The story that it builds is "
            f"`{spec}/02-story.md`. Where its author answered an attack, the document shows how."
        )
        return "\n\n".join([feature_brief(ctx, PROJECT_FILES), documents])

    # --- the gate ---

    def gate(self, ctx: StageContext, output: TechDesign, gate: GateResult) -> None:
        check_read_only(ctx, gate, self.document)
        check_sources(ctx, gate, [source.url for source in output.sources])
        wanted = {criterion.id for criterion in ctx.latest("story", Story).criteria}
        if output.verdict == "story_needs_change":
            _check_blockers(ctx, gate, output, wanted)
            return
        _check_facts(ctx, gate, output)
        _check_plan(ctx, gate, output, wanted)
        _check_security(ctx, gate, output)
        _check_limits(gate, output)
        _check_libraries(gate, output)
        claims = [step.text for step in output.steps]
        claims += [text for p in output.protections for text in (p.control, p.test)]
        claims += [item.how for item in output.verification]
        unclear = vague(claims, also=CLAIMS)
        gate.add("says what happens, not how good it is", not unclear, "; ".join(unclear))
        if ctx.run.iterations.get(self.key) and ctx.run.feedback.get(self.key):
            gate.add("says what changed", bool(output.changes))

    def outcome(self, ctx: StageContext, output: TechDesign, gate: GateResult) -> Outcome:
        """The user is asked only about what is expensive to take back or stays dangerous."""
        if output.verdict == "story_needs_change":
            blockers = [f"{b.criterion}: {b.problem} Instead: {b.instead}" for b in output.blockers]
            return Outcome("story_needs_change", "\n".join([output.summary, *blockers]))
        review = ctx.output(f"review-{self.key}", gate.iteration, Review)
        risks = [f"Open risk: {risk.text}" for risk in output.risks if risk.severity == "high"]
        risks += [
            f"The reviewer: {finding.comment}"
            for finding in (review.findings if review else [])
            if finding.severity == "high"
        ]
        decisions = [
            f"New library: {library.name} {library.version}. {library.why}"
            for library in output.libraries
        ]
        decisions += [
            f"Outside service: {service.name}. It gets: {service.sent}"
            for service in output.services
        ]
        decisions += [
            f"Stored data changes: {data.what} Way back: {data.way_back}"
            for data in output.stored_data
        ]
        if not (risks or decisions):
            return Outcome("ready")
        attacks = ctx.output(f"challenge-{self.key}", gate.iteration, Challenges)
        message = "\n".join([*risks, *decisions, *disagreements(attacks)])
        return Outcome("risky" if risks else "decide", message)

    # --- ARCHITECTURE.md, the backlog and CODE_STANDARDS.md ---

    def keep(self, ctx: StageContext, output: TechDesign, iteration: int, ask: Ask) -> str:
        """The Architect's result holds the changes to the first two, and code checks them. The
        standards are a call of their own, and only when something is missing or out of date."""
        if output.verdict != "ready":
            return ""
        standards = None
        if _standards_need_work(ctx, output):  # asked before anything is written
            standards = self._ask_for_standards(ctx, output, ask)
        words = ctx.user_words()
        report = ProjectReport()
        # ARCHITECTURE.md says how the application is today
        plans = ctx.run.spec_dir
        architecture = _new_to_architecture(ctx, output)
        report.add(ARCHITECTURE.update(ctx.clone, architecture, words, plans=plans))
        report.add(PRODUCT.update(ctx.clone, _holes_for_later(ctx, output), words))
        if standards is not None:
            report.add(_write_standards(ctx, standards))
        ctx.store.save_output(ctx.run.id, f"knowledge-{self.key}", iteration, report)
        return report.summary()

    def _ask_for_standards(
        self, ctx: StageContext, design: TechDesign, ask: Ask
    ) -> list[StandardsChange]:
        gaps = "\n".join(f"- {gap}" for gap in design.standards)
        task = "\n\n".join(
            filter(
                None,
                [
                    feature_brief(ctx, ("standards", "architecture")),
                    f"The design of this feature is `{ctx.run.spec_dir}/{self.document}`.",
                    f"The Architect found this missing or wrong:\n{gaps}" if gaps else "",
                    STANDARDS.state(ctx.clone),
                ],
            )
        )
        prompt = "\n".join([self.prompt("standards.md"), CODE_RULES.read_text(encoding="utf-8")])
        label = "keeps CODE_STANDARDS.md"
        return ask("standards", "files", prompt, task, StandardsKeeping, label).standards

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        return {"project": ProjectReport.together([turn.knowledge for turn in turns])}


def _standards_need_work(ctx: StageContext, design: TechDesign) -> bool:
    missing = STANDARDS.find(ctx.clone) is None
    return missing or bool(design.standards) or bool(STANDARDS.outdated(ctx.clone))


def _write_standards(ctx: StageContext, changes: list[StandardsChange]) -> FileReport:
    """A rule says what to do. One that only says how good the code should be is left out."""
    empty = [change for change in changes if vague([change.text], also=CLAIMS)]
    report = STANDARDS.update(
        ctx.clone,
        [change for change in changes if change not in empty],
        ctx.user_words(),
        pages=ctx.run.progress.pages,
        not_proof=ctx.run.spec_dir,
    )
    report.refused += [
        f"{change.action} {change.id or change.text}: it says how good, not what to do"
        for change in empty
    ]
    return report


def _new_to_architecture(ctx: StageContext, design: TechDesign) -> list[ArchitectureChange]:
    """A later turn names the same entries again: that is no change, and no fault to report."""
    there = {plain(entry.text).lower() for entry in ARCHITECTURE.read(ctx.clone)}
    return [
        change
        for change in design.architecture
        if change.action != "add" or plain(change.text).lower() not in there
    ]


def _holes_for_later(ctx: StageContext, design: TechDesign) -> list[ProductChange]:
    """Holes of today that this feature does not close go into the backlog, with their proof."""

    def words(quote: str) -> str:
        return plain(" ".join(quote.split())[:MAX_QUOTE])

    known = {(entry.file, words(entry.quote)) for entry in PRODUCT.read(ctx.clone)}
    changes = []
    for hole in design.weaknesses:
        file = inside(ctx.clone, hole.file)
        if hole.fixed_by or not file or (file, words(hole.quote)) in known:
            continue
        changes.append(
            ProductChange(
                action="add",
                section="backlog",
                text=f"Security ({hole.severity}): {hole.harm}"[:MAX_TEXT],
                source="code",
                file=file,
                quote=hole.quote[:MAX_QUOTE],
                why="a security hole met while designing",
            )
        )
    return changes


def _check_blockers(
    ctx: StageContext, gate: GateResult, design: TechDesign, wanted: set[str]
) -> None:
    insisted = any(d.kind == "design_change" and d.action == "continue" for d in ctx.run.decisions)
    if insisted:
        detail = "the user wants it built all the same: return `ready`"
        gate.add("the design is ready", False, detail)
    gate.add("says what stands in the way", bool(design.blockers))
    unknown = [b.criterion for b in design.blockers if b.criterion not in wanted]
    gate.add("blockers name criteria of the story", not unknown, ", ".join(unknown))
    unproven = [
        b.criterion
        for b in design.blockers
        if not is_proven(ctx.clone, b.file, b.quote, b.searched)
    ]
    gate.add("blockers are quoted or searched", not unproven, ", ".join(unproven))
    without = [b.criterion for b in design.blockers if not b.instead.strip()]
    gate.add("every blocker names a way out", not without, ", ".join(without))


def _check_facts(ctx: StageContext, gate: GateResult, design: TechDesign) -> None:
    gate.add("says what the code does today", bool(design.today))
    unproven = [
        fact.text
        for fact in design.today
        if not is_proven(ctx.clone, fact.file, fact.quote, fact.searched)
    ]
    gate.add("facts about the code are quoted or searched", not unproven, "; ".join(unproven))
    gate.add("describes the approach", bool(design.approach.strip()))
    wrong = [
        f"{interface.name}: not in {interface.file}"
        for interface in design.interfaces
        if interface.replaces and not is_quoted(ctx.clone, interface.file, interface.replaces)
    ]
    gate.add("the lines that interfaces replace are there", not wrong, ", ".join(wrong))


def _numbered(ids: list[str], prefix: str) -> bool:
    return all(re.fullmatch(rf"{prefix}-[1-9]\d*", i) for i in ids) and len(set(ids)) == len(ids)


def _path(file: str) -> str:
    return PurePosixPath(file.strip()).as_posix()


def _check_plan(ctx: StageContext, gate: GateResult, design: TechDesign, wanted: set[str]) -> None:
    ids = [decision.id for decision in design.decisions]
    gate.add("decisions numbered AD-1, AD-2, ...", _numbered(ids, "AD"), ", ".join(ids))
    alone = [d.id for d in design.decisions if not any(r.strip() for r in d.rejected)]
    gate.add("every decision names what it turned down", not alone, ", ".join(alone))

    planned = {criterion for step in design.steps for criterion in step.criteria}
    checked = {item.criterion for item in design.verification}
    for name, covered in (("has a step", planned), ("has a way to check it", checked)):
        missing = sorted(wanted - covered)
        gate.add(f"every criterion {name}", not missing, ", ".join(missing))
    unknown = sorted((planned | checked) - wanted)
    gate.add("no unknown criteria", not unknown, ", ".join(unknown))

    wrong = []
    for file in design.files:
        path = PurePosixPath(file.path)
        if path.is_absolute() or ".." in path.parts or ":" in file.path:
            wrong.append(f"{file.path} (outside the repository)")
        elif file.new == (ctx.clone / path).exists():
            state = "already exists" if file.new else "does not exist"
            wrong.append(f"{file.path} ({state})")
    gate.add("named files exist or are marked as new", not wrong, ", ".join(wrong))

    listed = {_path(file.path) for file in design.files}
    touched = {_path(file) for step in design.steps for file in step.files}
    apart = [f"{file}: in no step" for file in sorted(listed - touched)]
    apart += [f"{file}: not among the files" for file in sorted(touched - listed)]
    gate.add("steps and files match", not apart, ", ".join(apart))


def _check_security(ctx: StageContext, gate: GateResult, design: TechDesign) -> None:
    ids = [protection.id for protection in design.protections]
    gate.add("protections numbered SEC-1, SEC-2, ...", _numbered(ids, "SEC"), ", ".join(ids))
    known: Collection[str] = set(ids)
    placed = {p for step in design.steps for p in step.protections}
    missing = [i for i in ids if i not in placed]
    gate.add("every protection has a step", not missing, ", ".join(missing))
    unchecked = [p.id for p in design.protections if not (p.test.strip() or p.untestable.strip())]
    gate.add("every protection can be checked", not unchecked, ", ".join(unchecked))

    open_entrances = [
        entrance.name
        for entrance in design.entrances
        if not (entrance.protections or entrance.harmless_because.strip())
    ]
    proven = "every entrance is protected or harmless"
    gate.add(proven, not open_entrances, ", ".join(open_entrances))

    named = {p for entrance in design.entrances for p in entrance.protections}
    named |= {hole.fixed_by for hole in design.weaknesses if hole.fixed_by}
    unknown = sorted((placed | named) - set(known))
    gate.add("no unknown protections", not unknown, ", ".join(unknown))

    unproven = [
        f"{hole.file}: {hole.quote[:60]}"
        for hole in design.weaknesses
        if not is_quoted(ctx.clone, hole.file, hole.quote)
    ]
    gate.add("holes of today are quoted", not unproven, ", ".join(unproven))


def _check_limits(gate: GateResult, design: TechDesign) -> None:
    said = bool(design.growth) or bool(design.nothing_grows.strip())
    gate.add("says how far it holds", said)
    without = [item.what for item in design.growth if not re.search(r"\d", item.limit)]
    gate.add("every limit is a number", not without, ", ".join(without))


def _check_libraries(gate: GateResult, design: TechDesign) -> None:
    """A new library must be real, not deprecated, without known holes and not brand new."""
    problems = []
    for library in design.libraries:
        if library.ecosystem == "other":
            gate.notes.append(f"Not checked by the program: {library.name} {library.version}")
            continue
        if problem := packages.problem(library.ecosystem, library.name, library.version):
            problems.append(f"{library.name} {library.version}: {problem}")
    if design.libraries:
        gate.add("new libraries are sound", not problems, "; ".join(problems))
