from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from agent_dev.core.flow import Outcome
from agent_dev.core.models import EarlierTests, GateResult
from agent_dev.stages.base import (
    Stage,
    StageContext,
    Turn,
    check_allowed_files,
    feature_brief,
    feature_diff,
)
from agent_dev.stages.checks import run_acceptance, run_checks
from agent_dev.stages.qa.contract import Evidence, QaReport
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import Protection, TechDesign
from agent_dev.target.commands import CaseResult, app_server, free_port
from agent_dev.target.evidence import mentions


def _collect(
    ctx: StageContext, wanted: list[str], cases: list[CaseResult], output: QaReport
) -> Evidence:
    folder = (ctx.spec / "screenshots").resolve()
    screenshots = {}
    for result in output.results:
        path = (ctx.spec / result.screenshot).resolve()
        if result.screenshot and path.is_relative_to(folder) and path.is_file():
            screenshots[result.criterion] = result.screenshot
    earlier = ctx.output("tests-start", ctx.run.iterations.get("start", 0), EarlierTests)
    known = set(earlier.tests) if earlier else set()
    # every story counts from AC-1, so an older test with the same number proves another criterion
    passed = [case.name for case in cases if case.status == "passed" and case.test not in known]
    tests = {c: [name for name in passed if mentions(name, c)] for c in wanted}
    return Evidence(tests=tests, screenshots=screenshots)


def _testable(ctx: StageContext) -> list[Protection]:
    """The protections of the design that the running application has to show."""
    design = ctx.output("tech_design", ctx.run.iterations.get("tech_design", 0), TechDesign)
    return [p for p in design.protections if p.test.strip()] if design else []


class QaStage(Stage):
    key = "qa"
    role = "qa"
    output_model = QaReport
    gate_id = "B6"
    document = "05-qa.md"

    def task(self, ctx: StageContext) -> str:
        # The Developer's report is left out on purpose: QA judges the result, not the story told.
        spec = ctx.run.spec_dir
        globs = ", ".join(f"`{glob}`" for glob in ctx.profile.acceptance_tests)
        parts = [
            feature_brief(ctx),
            f"The story is `{spec}/02-story.md`, the design `{spec}/03-tech-design.md`.",
            f"Write acceptance tests under {globs}. Save screenshots under `{spec}/screenshots/`.",
        ]
        if protections := _testable(ctx):
            lines = "\n".join(f"- {p.id}: {p.test}" for p in protections)
            parts.append(f"Each protection of the design needs a test of its own:\n{lines}")
        return "\n\n".join([*parts, feature_diff(ctx)])

    def wants_challenge(self, output: QaReport) -> bool:
        return output.verdict == "ok"  # bugs go to the Developer at once

    @contextmanager
    def environment(self, ctx: StageContext) -> Iterator[str]:
        if not ctx.profile.run:
            yield "The project has no run command, so no application is running."
            return
        log = ctx.log_path("app-for-qa")
        with app_server(ctx.profile.run, ctx.clone, free_port(), log) as url:
            yield f"The application runs at {url}."

    def gate(self, ctx: StageContext, output: QaReport, gate: GateResult) -> None:
        if output.verdict == "blocked":
            gate.add("asks a question", bool(output.question.strip()))
            return
        changes = ctx.changes(self.document)
        check_allowed_files(ctx, gate, "qa", changes)
        wanted = [criterion.id for criterion in ctx.latest("story", Story).criteria]
        results = {result.criterion: result for result in output.results}
        missing = [c for c in wanted if c not in results]
        gate.add("every criterion has a result", not missing, ", ".join(missing))
        # QA's own files must be clean: the Developer is not allowed to fix them
        run_checks(ctx, gate, ("lint", "build"))

        check, cases = run_acceptance(ctx)
        ctx.clean_up_after_checks(changes, self.document)
        protections = [protection.id for protection in _testable(ctx)]
        evidence = _collect(ctx, [*wanted, *protections], cases, output)
        ctx.store.save_output(ctx.run.id, "evidence-qa", gate.iteration, evidence)

        if output.verdict == "bugs":
            gate.add("describes the bugs", bool(output.bugs))
            gate.notes.append(
                "Acceptance tests, recorded but not required for a bug report: "
                + check.detail.split("\n")[0]
            )
            gate.notes += [f"Failing test: `{c.name}`" for c in cases if c.status != "passed"]
            return
        gate.checks.append(check)
        skipped = [case.name for case in cases if case.status == "skipped"]
        gate.add("no test skipped", not skipped, ", ".join(skipped))
        failed = [r.criterion for r in output.results if r.status != "pass"]
        gate.add("no criterion marked as failed", not failed, ", ".join(failed))
        unproven = [
            c for c in wanted if not evidence.tests.get(c) and c not in evidence.screenshots
        ]
        proven = "every criterion has a new test or a screenshot"
        gate.add(proven, not unproven, ", ".join(unproven))
        if protections:  # a screenshot cannot show that an attack fails
            untested = [p for p in protections if not evidence.tests.get(p)]
            gate.add("every protection has a new test", not untested, ", ".join(untested))

    def outcome(self, ctx: StageContext, output: QaReport, gate: GateResult) -> Outcome:
        if output.verdict == "blocked":
            return Outcome("blocked", output.question)
        if output.verdict == "ok":
            return Outcome("ok")
        lines = [f"QA found bugs. {output.summary}"]
        for number, bug in enumerate(output.bugs, 1):
            lines.append(f"{number}. {bug.title} ({bug.criterion or 'no criterion'})")
            lines += [f"   - {step}" for step in bug.steps]
            lines.append(f"   Expected: {bug.expected} Actual: {bug.actual}")
        return Outcome("bugs", "\n".join(lines))

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        evidence = {
            turn.number: ctx.output("evidence-qa", turn.number, Evidence) or Evidence()
            for turn in turns
        }
        return {"evidence": evidence, "protections": _testable(ctx)}
