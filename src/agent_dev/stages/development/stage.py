import re

from agent_dev.core.flow import Outcome
from agent_dev.core.models import GateResult
from agent_dev.stages.base import (
    Stage,
    StageContext,
    check_allowed_files,
    feature_brief,
    feature_diff,
)
from agent_dev.stages.checks import run_checks
from agent_dev.stages.development.contract import DevReport
from agent_dev.target import knowledge, project_files

REQUIRED_DOCS = ("README.md", "CLAUDE.md")
TEST_FILE = re.compile(
    r"(^|/)(tests?/.*|test_[^/]*\.py|[^/]*_test\.(py|go)|[^/]*\.(test|spec)\.\w+)$"
)


class DevelopmentStage(Stage):
    key = "development"
    role = "developer"
    output_model = DevReport
    gate_id = "B5"
    document = "04-development.md"

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = f"The story is `{spec}/02-story.md`, the design `{spec}/03-tech-design.md`."
        if ctx.run.iterations.get("qa"):
            documents += f" The QA report is `{spec}/05-qa.md`."
        globs = ", ".join(f"`{glob}`" for glob in ctx.profile.acceptance_tests)
        kept = [knowledge.FILE_NAME, *(file.name for file in project_files.FILES.values())]
        return "\n\n".join(
            [
                feature_brief(ctx, ("architecture",)),
                documents,
                f"Do not change the acceptance tests ({globs}), `{spec}/`, `.agent-dev.toml` or "
                f"any of {', '.join(f'`{name}`' for name in kept)}.",
            ]
        )

    def wants_challenge(self, output: DevReport) -> bool:
        return output.status == "done"

    def challenge_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        documents = (
            f"The Developer's report is `{spec}/{self.document}`, the story `{spec}/02-story.md`, "
            f"the design `{spec}/03-tech-design.md`."
        )
        return "\n\n".join([feature_brief(ctx), documents, feature_diff(ctx)])

    def knowledge_task(self, ctx: StageContext, output: DevReport) -> str:
        if output.status != "done":
            return ""
        story = f"The story is `{ctx.run.spec_dir}/02-story.md`."
        state = knowledge.state(ctx.clone)
        return "\n\n".join([feature_brief(ctx), story, state, feature_diff(ctx)])

    def gate(self, ctx: StageContext, output: DevReport, gate: GateResult) -> None:
        if output.status == "blocked":
            gate.add("asks a question", bool(output.question.strip()))
            return
        changes = ctx.changes(self.document)
        gate.add("there are changes", bool(changes))
        check_allowed_files(ctx, gate, "developer", changes)
        missing = [name for name in REQUIRED_DOCS if not (ctx.clone / name).is_file()]
        gate.add("README.md and CLAUDE.md exist", not missing, ", ".join(missing))
        run_checks(ctx, gate)
        ctx.clean_up_after_checks(changes, self.document)
        for path, status in sorted(changes.items()):
            existing = status in "MD" and TEST_FILE.search(path)
            if existing and not ctx.profile.is_acceptance_test(path):
                verb = "Changed" if status == "M" else "Removed"
                gate.notes.append(f"{verb} an existing test: `{path}`")

    def outcome(self, ctx: StageContext, output: DevReport, gate: GateResult) -> Outcome:
        if output.status == "blocked":
            return Outcome("blocked", output.question)
        return Outcome("done")
