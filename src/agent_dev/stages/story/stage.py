import re

from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, GateResult
from agent_dev.stages.analysis.contract import AnalysisPass
from agent_dev.stages.base import Stage, StageContext, check_allowed_files, feature_brief
from agent_dev.stages.challenges import disagreements
from agent_dev.stages.story.contract import Story


class StoryStage(Stage):
    key = "story"
    role = "product_owner"
    reviewer = "story_reviewer"
    output_model = Story
    gate_id = "B2"
    document = "02-story.md"

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        parts = [feature_brief(ctx), f"The Analyst's assessment is in `{spec}/01-analysis.md`."]
        if ctx.run.iterations.get(self.key):
            parts.append(f"Your previous version is in `{spec}/{self.document}`.")
        parts.append(f"Write the mockups into `{spec}/mockups/`.")
        return "\n\n".join(parts)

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
        gate.add("says what is out of scope", bool(output.out_of_scope))
        _check_rules(ctx, gate, output)

        without = [e.name for e in output.ui_elements if e.mockup not in output.mockups]
        gate.add("every UI element has a mockup", not without, ", ".join(without))
        folder = ctx.spec / "mockups"
        missing = [
            name
            for name in output.mockups
            if not re.fullmatch(r"[\w\-]+\.html", name) or not (folder / name).is_file()
        ]
        gate.add("mockup files exist", not missing, ", ".join(missing))
        check_allowed_files(ctx, gate, "product_owner", ctx.changes(self.document))

    def outcome(self, ctx: StageContext, output: Story, gate: GateResult) -> Outcome:
        challenges = ctx.output(f"challenge-{self.key}", gate.iteration, Challenges)
        open_points = disagreements(challenges)
        intro = ["The Analyst and the Product Owner disagree here:"] if open_points else []
        return Outcome("done", "\n".join([*intro, *open_points]))


def _check_rules(ctx: StageContext, gate: GateResult, story: Story) -> None:
    """Nothing the Analyst found out may get lost: rule -> criterion -> step -> test."""
    wanted = {rule.id for rule in ctx.latest("analysis", AnalysisPass).analysis.story.rules}
    covered = {rule for criterion in story.criteria for rule in criterion.rules}
    left_out = {item.rule for item in story.left_out if item.reason.strip()}
    missing = sorted(wanted - covered - left_out)
    gate.add("every rule of the analysis has a criterion", not missing, ", ".join(missing))
    unknown = sorted((covered | left_out) - wanted)
    gate.add("no unknown rules", not unknown, ", ".join(unknown))
