from pathlib import Path
from typing import Any

from agent_dev.agents import skills
from agent_dev.core.flow import Outcome
from agent_dev.core.models import GateResult, SkillsUsed
from agent_dev.stages.base import (
    Assignment,
    Stage,
    StageContext,
    Turn,
    check_allowed_files,
    feature_brief,
    feature_diff,
    render_template,
)
from agent_dev.stages.checks import run_checks
from agent_dev.stages.development.contract import DevPlan, DevReport
from agent_dev.stages.development.gate import check_planned_tests, check_work
from agent_dev.stages.development.planning import check_plan
from agent_dev.target import knowledge, project_files
from agent_dev.target.evidence import is_test_file
from agent_dev.target.project_files import ARCHITECTURE, DESIGN, PRODUCT, SPEC, STANDARDS

REQUIRED_DOCS = ("README.md", "CLAUDE.md")
CODE_RULES = Path(__file__).parent.parent / "_shared" / "code.md"
# where the Developer's own test runs may put their results: never part of the feature
OWN_JUNIT = ".agent-dev/tmp/junit.xml"
# what the Developer is told to read, and when
_READING = (
    ("CLAUDE.md", "before anything else"),
    ("README.md", "before anything else"),
    (STANDARDS, "before you plan: how code is written here"),
    (ARCHITECTURE, "before you plan: where trust ends, what every change follows, the limits"),
    (knowledge.FILE, "before you change an area: what earlier work learned, and its pitfalls"),
    (SPEC, "the areas that you change: how they behave today"),
    (DESIGN, "when you change what people see"),
    (PRODUCT, "when the story leaves room and you need to know what the product is for"),
)


class DevelopmentStage(Stage):
    key = "development"
    role = "developer"
    output_model = DevReport
    plan_model = DevPlan
    gate_id = "B5"
    document = "04-development.md"

    def assignment(self, ctx: StageContext) -> Assignment:
        prompts = (self.prompt(), CODE_RULES.read_text(encoding="utf-8"))
        return Assignment("\n".join(prompts), self.output_model)

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"The story is `{spec}/02-story.md`, the design `{spec}/03-tech-design.md`, the "
            f"analysis `{spec}/01-analysis.md`."
        )
        if ctx.run.iterations.get("qa"):
            documents += f" The QA report is `{spec}/05-qa.md`."
        globs = ", ".join(f"`{glob}`" for glob in ctx.profile.acceptance_tests)
        kept = [knowledge.FILE_NAME, *(file.name for file in project_files.FILES.values())]
        return "\n\n".join(
            filter(
                None,
                [
                    feature_brief(ctx),
                    documents,
                    _reading_list(ctx),
                    _commands(ctx),
                    f"Do not change the acceptance tests ({globs}), `{spec}/`, `.agent-dev.toml` "
                    f"or any of {', '.join(f'`{name}`' for name in kept)}.",
                ],
            )
        )

    def plan_gate(self, ctx: StageContext, plan: DevPlan, gate: GateResult) -> None:
        check_plan(ctx, plan, gate)

    def plan_text(self, ctx: StageContext, plan: DevPlan) -> str:
        return render_template(self.folder, "plan_text.md.j2", plan=plan).strip()

    def stopped_by(self, plan: DevPlan) -> DevReport | None:
        if plan.verdict != "blocked":
            return None
        return DevReport(status="blocked", summary=plan.summary, question=plan.question)

    def wants_challenge(self, output: DevReport) -> bool:
        return output.status == "done"

    def challenge_prompt(self) -> str:
        return f"{super().challenge_prompt()}\n{CODE_RULES.read_text(encoding='utf-8')}"

    def challenge_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"The Developer's report is `{spec}/{self.document}`, the story `{spec}/02-story.md`, "
            f"the design `{spec}/03-tech-design.md`."
        )
        brief = feature_brief(ctx, ("standards", "architecture"))
        return "\n\n".join([brief, documents, feature_diff(ctx)])

    def knowledge_task(self, ctx: StageContext, output: DevReport) -> str:
        if output.status != "done":
            return ""
        story = f"The story is `{ctx.run.spec_dir}/02-story.md`."
        state = knowledge.state(ctx.clone)
        learned = "\n".join(f"- {point}" for point in output.learned)
        noted = f"The Developer noted:\n{learned}" if learned else ""
        parts = [feature_brief(ctx), story, state, noted, feature_diff(ctx)]
        return "\n\n".join(filter(None, parts))

    def gate(self, ctx: StageContext, output: DevReport, gate: GateResult) -> None:
        if output.status == "blocked":
            gate.add("asks a question", bool(output.question.strip()))
            return
        changes = ctx.changes(self.document)
        gate.add("there are changes", bool(changes))
        check_allowed_files(ctx, gate, "developer", changes)
        missing = [name for name in REQUIRED_DOCS if not (ctx.clone / name).is_file()]
        gate.add("README.md and CLAUDE.md exist", not missing, ", ".join(missing))
        plan = ctx.output(f"plan-{self.key}", gate.iteration, DevPlan)
        check_work(ctx, output, plan, changes, gate)
        cases = run_checks(ctx, gate)
        ctx.clean_up_after_checks(changes, self.document)
        if plan:
            check_planned_tests(ctx, plan, cases, gate)
        for path, status in sorted(changes.items()):
            existing = status in "MD" and is_test_file(path)
            if existing and not ctx.profile.is_acceptance_test(path):
                verb = "Changed" if status == "M" else "Removed"
                gate.notes.append(f"{verb} an existing test file: `{path}`")

    def outcome(self, ctx: StageContext, output: DevReport, gate: GateResult) -> Outcome:
        if output.status == "blocked":
            return Outcome("blocked", output.question)
        return Outcome("done")

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        plans, read = {}, {}
        for turn in turns:
            plan = ctx.output(f"plan-{self.key}", turn.number, DevPlan)
            plans[turn.number] = self.plan_text(ctx, plan) if plan else ""
            used = ctx.output(f"skills-{self.key}", turn.number, SkillsUsed)
            read[turn.number] = used.names if used else []
        return {"plans": plans, "read": read}

    def skills(self, ctx: StageContext, part: str) -> tuple[str, ...]:
        if ctx.settings.values["DEVELOPER_SKILLS"] != "on":
            return ()
        turn = ctx.run.iterations.get(self.key, 0) + 1
        plan = ctx.output(f"plan-{self.key}", turn, DevPlan)
        files = [file for part in plan.slices for file in part.files] if plan else []
        mockups = any((ctx.clone / ctx.run.spec_dir / "mockups").glob("*"))
        fixing = ctx.run.round > 1
        return skills.for_developer(part, fixing, mockups or skills.changes_ui(files))


def _reading_list(ctx: StageContext) -> str:
    """The files that say something about the project, each with when to read it."""
    lines = []
    for file, when in _READING:
        if isinstance(file, str):
            path = ctx.clone / file if (ctx.clone / file).is_file() else None
        else:
            path = file.find(ctx.clone)
        if path:
            lines.append(f"- `{path.name}`: {when}.")
    for skill in sorted(ctx.clone.glob(".claude/skills/*/SKILL.md")):
        place = skill.relative_to(ctx.clone).as_posix()
        lines.append(f"- `{place}`: when it fits. {_description(skill)}".rstrip())
    heading = "Files that say something about this project, each to read when it applies:"
    return "\n".join([heading, *lines]) if lines else ""


def _description(skill: Path) -> str:
    """What the front matter of a skill of the repository says it is for."""
    text = skill.read_text(encoding="utf-8", errors="replace")
    for line in text.split("\n---", 1)[0].splitlines():
        if line.startswith("description:"):
            return line.removeprefix("description:").strip().strip("\"'")[:200]
    return ""


def _commands(ctx: StageContext) -> str:
    known = [
        f"- {name}: `{command.replace('{junit}', OWN_JUNIT)}`"
        for name in ("lint", "build", "test")
        if (command := getattr(ctx.profile, name))
    ]
    return "\n".join(["The checks of this project:", *known]) if known else ""
