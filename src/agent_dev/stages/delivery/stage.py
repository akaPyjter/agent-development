from typing import Any

from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, GateResult, Review
from agent_dev.stages.base import Ask, Stage, StageContext, Turn, feature_brief, feature_diff
from agent_dev.stages.challenges import disagreements
from agent_dev.stages.checks import run_acceptance, run_checks
from agent_dev.stages.delivery.contract import DeliveryFacts, DeliveryReport
from agent_dev.stages.qa.contract import Evidence, QaReport
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.target.entries import FileReport
from agent_dev.target.evidence import find_test
from agent_dev.target.project_files import (
    ARCHITECTURE,
    PRODUCT,
    SPEC,
    ArchitectureChange,
    ProjectReport,
    SpecChange,
)
from agent_dev.target.workspace import changed_files, drop_noise


class DeliveryStage(Stage):
    key = "delivery"
    reviewer = "code_reviewer"
    report_model = DeliveryReport
    gate_id = "B7"
    document = "06-delivery.md"

    def review_task(self, ctx: StageContext) -> str:
        spec = ctx.run.spec_dir
        story = f"The story is `{spec}/02-story.md`, the design `{spec}/03-tech-design.md`."
        brief = feature_brief(ctx, ("spec", "design", "architecture"))
        return "\n\n".join([brief, story, feature_diff(ctx)])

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

    def keep(self, ctx: StageContext, output: None, iteration: int, ask: Ask) -> str:
        """SPEC.md gets what the feature changed and ARCHITECTURE.md its protections, as far as a
        passing test proves them, and the backlog loses what is built. No agent is asked.

        When you sent the result back, none of what the last delivery wrote has to hold any more.
        So these files begin again as they were before the first one.
        """
        earlier = [
            ctx.output(f"knowledge-{self.key}", n, DeliveryReport) for n in range(1, iteration)
        ]
        base = next((report.base for report in earlier if report), ctx.run.checkpoint)
        changed = changed_files(ctx.clone, base)
        written = (SPEC, PRODUCT, ARCHITECTURE)
        others = [path for path in changed if not any(file.is_it(path) for file in written)]
        drop_noise(ctx.clone, keep=others, since=base)

        story = ctx.latest("story", Story)
        report = DeliveryReport(base=base)
        report.add(_write_specification(ctx, story))
        if design := _design(ctx):
            report.add(_write_protections(ctx, design))
        built = story.backlog_item and not ctx.run.bugs_accepted
        if built and any(entry.id == story.backlog_item for entry in PRODUCT.read(ctx.clone)):
            reason = f"built: {ctx.run.feature}"
            report.add(PRODUCT.drop(ctx.clone, story.backlog_item, reason))
        ctx.store.save_output(ctx.run.id, f"knowledge-{self.key}", iteration, report)
        return report.summary()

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
        developed = (g for g in run.gates if g.stage == "development" and g.passed)
        notes = [note for gate in developed for note in gate.notes]
        design, evidence = _design(ctx), _evidence(ctx)
        risks = [r.text for r in design.risks if r.severity == "high"] if design else []
        unshown = []
        for protection in design.protections if design else []:
            if not protection.test.strip():
                why = f"no test can show it, check {protection.where}"
                unshown.append(f"{protection.id} ({why}): {protection.control}")
            elif not evidence.tests.get(protection.id):
                unshown.append(f"{protection.id} (no passing test): {protection.control}")
        return DeliveryFacts(
            changed_files=changed,
            open_findings=findings,
            disagreements=rejected,
            open_bugs=bugs,
            developer_notes=list(dict.fromkeys(notes)),
            open_risks=risks,
            open_protections=unshown,
        )

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        latest_gates = {(g.stage, g.iteration): g for g in ctx.run.gates}
        acceptance = (ctx.profile.acceptance or "").replace("{junit}", "junit.xml")
        start = (ctx.profile.run or "").replace("{port}", "8000")
        test = (ctx.profile.test or "").replace("{junit}", "junit.xml")
        reports = [turn.knowledge for turn in turns if turn.knowledge]
        return {
            "facts": self._facts(ctx, turns[-1].number),
            "gates": list(latest_gates.values()),
            "profile": ctx.profile,
            "start": start,
            "test": test,
            "acceptance": acceptance,
            "tokens": sum(call.tokens_in + call.tokens_out for call in ctx.run.usage),
            "seconds": sum(call.seconds for call in ctx.run.usage),
            "cost": sum(call.cost_usd for call in ctx.run.usage),
            "project": reports[-1] if reports else ProjectReport(),
        }


def _design(ctx: StageContext) -> TechDesign | None:
    return ctx.output("tech_design", ctx.run.iterations.get("tech_design", 0), TechDesign)


def _evidence(ctx: StageContext) -> Evidence:
    return ctx.output("evidence-qa", ctx.run.iterations.get("qa", 0), Evidence) or Evidence()


def _feature_tests(ctx: StageContext) -> dict[str, str]:
    """The acceptance tests of this feature: an older file may hold a test of the same name."""
    return {
        path: (ctx.clone / path).read_text(encoding="utf-8", errors="replace")
        for path, status in changed_files(ctx.clone, ctx.run.base_commit).items()
        if status != "D" and ctx.profile.is_acceptance_test(path)
    }


def _write_protections(ctx: StageContext, design: TechDesign) -> FileReport:
    """A protection that a passing test shows is a rule of the system from now on."""
    evidence, tests = _evidence(ctx), _feature_tests(ctx)
    changes = []
    for protection in design.protections:
        names = evidence.tests.get(protection.id, [])
        found = (find_test(name, protection.id, tests) for name in names)
        if proof := next(filter(None, found), None):
            path, name = proof
            changes.append(
                ArchitectureChange(
                    action="add",
                    section="rules",
                    text=protection.control,
                    source="code",
                    file=path,
                    quote=name,
                    why=f"built: {ctx.run.feature}",
                )
            )
    return ARCHITECTURE.update(ctx.clone, changes)


def _write_specification(ctx: StageContext, story: Story) -> FileReport:
    """The lines of the story whose criteria all have a passing test, with that test as proof.

    The first line that replaces an entry takes its place. Others that replace the same one, and
    those whose entry is gone by now, are added.
    """
    evidence, tests = _evidence(ctx), _feature_tests(ctx)
    to_replace = {entry.id for entry in SPEC.read(ctx.clone)}
    changes, unproven = [], []
    for line in story.spec:
        without = [c for c in line.criteria if not evidence.tests.get(c)]
        found = (
            find_test(name, criterion, tests)
            for criterion in line.criteria
            for name in evidence.tests.get(criterion, [])
        )
        proof = None if without else next(filter(None, found), None)
        if not proof:
            missing = ", ".join(without or line.criteria)
            unproven.append(f"add {line.text}: no passing test for {missing}")
            continue
        path, name = proof
        old = line.replaces if line.replaces in to_replace else ""
        to_replace.discard(old)
        changes.append(
            SpecChange(
                action="update" if old else "add",
                id=old,
                section=line.area,
                text=line.text,
                source="code",
                file=path,
                quote=name,
                why=f"built: {ctx.run.feature}",
            )
        )
    report = SPEC.update(ctx.clone, changes)
    report.refused += unproven
    return report
