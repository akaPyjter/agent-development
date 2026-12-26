import re

from agent_dev.core.flow import Outcome
from agent_dev.core.models import GateResult
from agent_dev.stages.base import Stage, StageContext, check_allowed_files, feature_brief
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
        parts = [feature_brief(ctx.run), f"The Analyst's assessment is in `{spec}/01-analysis.md`."]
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
        return Outcome("done")
