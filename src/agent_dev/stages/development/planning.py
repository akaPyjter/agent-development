"""The gate of the Developer's plan: what code can check before a single line is written."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from agent_dev.agents.roles import ROLES
from agent_dev.core.models import GateResult
from agent_dev.stages.base import StageContext, check_sources
from agent_dev.stages.development.contract import DevPlan, DevReport
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.target.evidence import is_quoted, is_test_file


def check_plan(ctx: StageContext, plan: DevPlan, gate: GateResult) -> None:
    check_sources(ctx, gate, [source.url for source in plan.sources])
    if plan.verdict == "blocked":
        gate.add("asks a question", bool(plan.question.strip()))
        return
    first = not _built_before(ctx)
    gate.add("has slices", bool(plan.slices))
    _check_coverage(ctx, gate, plan, first)
    _check_reuse(ctx, gate, plan)
    _check_files(ctx, gate, plan)
    _check_tests(ctx, gate, plan, first)
    if ctx.run.round > 1:  # something was found wrong, or you sent the result back
        _check_causes(ctx, gate, plan)
    gate.add("names a weak point", any(point.strip() for point in plan.weak_points))


def _built_before(ctx: StageContext) -> bool:
    """A turn that only asked you something has built nothing yet."""
    turns = range(1, ctx.run.iterations.get("development", 0) + 1)
    reports = (ctx.output("development", number, DevReport) for number in turns)
    return any(report and report.status == "done" for report in reports)


def _wanted(ctx: StageContext) -> set[str]:
    """The criteria of the story and the protections of the design."""
    story = ctx.output("story", ctx.run.iterations.get("story", 0), Story)
    design = ctx.output("tech_design", ctx.run.iterations.get("tech_design", 0), TechDesign)
    wanted = {criterion.id for criterion in story.criteria} if story else set()
    return wanted | ({protection.id for protection in design.protections} if design else set())


def _check_coverage(ctx: StageContext, gate: GateResult, plan: DevPlan, first: bool) -> None:
    wanted = _wanted(ctx)
    covered = {item for part in plan.slices for item in part.covers}
    if first:  # a later turn touches what it fixes, not the whole story
        missing = sorted(wanted - covered)
        name = "every criterion and protection has a slice"
        gate.add(name, not missing, ", ".join(missing))
    covered |= {item for test in plan.tests for item in test.covers}
    unknown = sorted(covered - wanted)
    gate.add("no unknown criteria or protections", not unknown, ", ".join(unknown))


def _check_reuse(ctx: StageContext, gate: GateResult, plan: DevPlan) -> None:
    unproven = [item.what for item in plan.reuse if not is_quoted(ctx.clone, item.file, item.quote)]
    gate.add("reused code is quoted", not unproven, "; ".join(unproven))
    empty = [item.what for item in plan.new if not (item.searched.strip() and item.why_new.strip())]
    gate.add("new code says what was searched", not empty, "; ".join(empty))


def _outside(path: str) -> bool:
    pure = PurePosixPath(path)
    return pure.is_absolute() or ".." in pure.parts or ":" in path


def _check_files(ctx: StageContext, gate: GateResult, plan: DevPlan) -> None:
    planned = [file for part in plan.slices for file in part.files]
    planned += [test.file for test in plan.tests]
    refused = sorted(
        {
            path
            for path in planned
            if _outside(path)
            or not ROLES["developer"].may_write(path, ctx.run.spec_dir, ctx.profile)
        }
    )
    detail = f"the Developer may not change: {', '.join(refused)}" if refused else ""
    gate.add("planned files may be changed", not refused, detail)


def _check_tests(ctx: StageContext, gate: GateResult, plan: DevPlan, first: bool) -> None:
    unclear = [t.name or t.file for t in plan.tests if not (t.name.strip() and t.catches.strip())]
    gate.add("every test has a name and a break to catch", not unclear, "; ".join(unclear))
    wrong = sorted(
        {
            test.file
            for test in plan.tests
            if not is_test_file(test.file) or ctx.profile.is_acceptance_test(test.file)
        }
    )
    gate.add("planned tests go into test files", not wrong, ", ".join(wrong))
    if first:
        gate.add("plans a test", bool(plan.tests))
    integration = any(test.kind == "integration" for test in plan.tests)
    detail = "" if integration else plan.no_integration_test.strip()
    gate.add("an integration test, or why there is none", integration or bool(detail), detail)
    missing = [entry for entry in plan.guards if not (ctx.clone / _file_of(entry)).is_file()]
    gate.add("the guarding tests exist", not missing, ", ".join(missing))


def _file_of(entry: str) -> str:
    """The file of an entry, also when the name of a test or a note follows it."""
    return re.split(r"::|\s+\(", entry.strip(), maxsplit=1)[0]


def _check_causes(ctx: StageContext, gate: GateResult, plan: DevPlan) -> None:
    gate.add("says the cause of what was found", bool(plan.causes))
    unproven = [c.problem for c in plan.causes if not is_quoted(ctx.clone, c.file, c.quote)]
    gate.add("causes are quoted", not unproven, "; ".join(unproven))
    names = {test.name for test in plan.tests}
    unchecked = [c.problem for c in plan.causes if not (c.test in names or c.untestable.strip())]
    gate.add("every fix has a test, or why none", not unchecked, "; ".join(unchecked))
