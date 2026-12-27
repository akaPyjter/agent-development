from typing import Any

from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, GateResult, Review
from agent_dev.stages.base import Stage, StageContext, Turn, feature_brief, feature_diff
from agent_dev.stages.challenges import disagreements
from agent_dev.stages.checks import run_acceptance, run_checks
from agent_dev.stages.delivery.contract import DeliveryFacts
from agent_dev.stages.qa.contract import QaReport
from agent_dev.target.workspace import changed_files, drop_noise


class DeliveryStage(Stage):
    key = "delivery"
    reviewer = "code_reviewer"
    gate_id = "B7"
    document = "06-delivery.md"

    def review_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        story = f"The story is `{spec}/02-story.md`, the design `{spec}/03-tech-design.md`."
        return "\n\n".join([feature_brief(ctx), story, feature_diff(ctx)])

    def gate(self, ctx: StageContext, output: None, gate: GateResult) -> None:
        dirty = ctx.changes(self.document)
        gate.add("everything is committed", not dirty, ", ".join(sorted(dirty)))
        run_checks(ctx, gate)
        check, cases = run_acceptance(ctx)
        if check.status == "fail" and cases and ctx.run.bugs_accepted:
            # the tests did run; their failures are the bugs you chose to deliver
            summary = check.detail.split("\n")[0]
            check = check.model_copy(update={"status": "open_bugs", "detail": summary})
            gate.notes += [f"Failing test: `{c.name}`" for c in cases if c.status != "passed"]
        gate.checks.append(check)
        drop_noise(ctx.clone, keep=dirty, since=ctx.run.checkpoint)

    def outcome(self, ctx: StageContext, output: None, gate: GateResult) -> Outcome:
        if gate.passed:
            return Outcome("done")
        failures = "\n".join(f"{check.name}: {check.detail}" for check in gate.failures)
        return Outcome("checks_failed", failures)

    def _facts(self, ctx: StageContext, upto: int) -> DeliveryFacts:
        run = ctx.run
        changed = {
            path: status
            for path, status in changed_files(ctx.clone, run.base_commit).items()
            if not path.startswith(f"{run.spec_dir}/")
        }
        findings = []
        for stage in ("story", "tech_design", "delivery"):
            number = upto if stage == self.key else run.iterations.get(stage, 0)
            review = ctx.output(f"review-{stage}", number, Review)
            for finding in review.findings if review else []:
                findings.append(f"**{finding.severity}** ({finding.file}): {finding.comment}")
        rejected = []
        # you saw those of the story when you approved it, unless the run did that for you
        unseen = ("story",) if run.full_auto else ()
        for stage in (*unseen, "tech_design", "development", "qa"):
            for number in range(1, run.iterations.get(stage, 0) + 1):
                challenges = ctx.output(f"challenge-{stage}", number, Challenges)
                rejected += [f"{stage}, {line}" for line in disagreements(challenges)]
        qa = ctx.output("qa", run.iterations.get("qa", 0), QaReport)
        bugs = (
            [f"{b.title} ({b.criterion})" for b in qa.bugs] if qa and qa.verdict == "bugs" else []
        )
        notes = [n for g in run.gates if g.stage == "development" for n in g.notes]
        return DeliveryFacts(
            changed_files=changed,
            open_findings=findings,
            disagreements=rejected,
            open_bugs=bugs,
            test_changes=list(dict.fromkeys(notes)),
        )

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        latest_gates = {(g.stage, g.iteration): g for g in ctx.run.gates}
        acceptance = (ctx.profile.acceptance or "").replace("{junit}", "junit.xml")
        start = (ctx.profile.run or "").replace("{port}", "8000")
        return {
            "facts": self._facts(ctx, turns[-1].number),
            "gates": list(latest_gates.values()),
            "profile": ctx.profile,
            "start": start,
            "acceptance": acceptance,
            "tokens": sum(call.tokens_in + call.tokens_out for call in ctx.run.usage),
            "seconds": sum(call.seconds for call in ctx.run.usage),
            "cost": sum(call.cost_usd for call in ctx.run.usage),
        }
