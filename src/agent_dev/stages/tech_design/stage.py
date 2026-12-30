from pathlib import PurePosixPath

from agent_dev.core.flow import Outcome
from agent_dev.core.models import GateResult
from agent_dev.stages.base import Stage, StageContext, check_read_only, feature_brief
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import TechDesign


class TechDesignStage(Stage):
    key = "tech_design"
    role = "architect"
    reviewer = "design_reviewer"
    output_model = TechDesign
    gate_id = "B4"
    document = "03-tech-design.md"

    def task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        return "\n\n".join(
            [
                feature_brief(ctx),
                f"The approved story is `{spec}/02-story.md`. The analysis is "
                f"`{spec}/01-analysis.md`.",
            ]
        )

    def wants_review(self, output: TechDesign) -> bool:
        return output.verdict == "ready"

    def wants_challenge(self, output: TechDesign) -> bool:
        return output.verdict == "ready"

    def gate(self, ctx: StageContext, output: TechDesign, gate: GateResult) -> None:
        check_read_only(ctx, gate, self.document)
        if output.verdict == "story_needs_change":
            gate.add("says why the story needs a change", bool(output.reason.strip()))
            return
        wanted = {criterion.id for criterion in ctx.latest("story", Story).criteria}
        planned = {c for step in output.steps for c in step.criteria}
        checked = {v.criterion for v in output.verification}
        for name, covered in (("has a step", planned), ("has a way to check it", checked)):
            missing = sorted(wanted - covered)
            gate.add(f"every criterion {name}", not missing, ", ".join(missing))
        unknown = sorted((planned | checked) - wanted)
        gate.add("no unknown criteria", not unknown, ", ".join(unknown))

        wrong = []
        for file in output.files:
            path = PurePosixPath(file.path)
            if path.is_absolute() or ".." in path.parts or ":" in file.path:
                wrong.append(f"{file.path} (outside the repository)")
            elif file.new == (ctx.clone / path).exists():
                state = "already exists" if file.new else "does not exist"
                wrong.append(f"{file.path} ({state})")
        gate.add("named files exist or are marked as new", not wrong, ", ".join(wrong))

    def outcome(self, ctx: StageContext, output: TechDesign, gate: GateResult) -> Outcome:
        if output.verdict == "story_needs_change":
            return Outcome("story_needs_change", output.reason)
        return Outcome("ready")
