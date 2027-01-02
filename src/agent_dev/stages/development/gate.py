"""What gate B5 holds the Developer's work to, beyond the checks of the repository itself.

Each check reads the change or the results of the tests, never what the Developer says about them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import PurePosixPath

from agent_dev.core.models import GateResult
from agent_dev.stages.base import StageContext
from agent_dev.stages.development.contract import ChangedCheck, DevPlan, DevReport, PlannedTest
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.target.commands import CaseResult
from agent_dev.target.manifests import new_dependencies, normalized
from agent_dev.target.weakened import SOURCE_SUFFIXES, Weakening, weakenings

# what a source file begins with, before the comment that says what it is for
_BEFORE_THE_COMMENT = re.compile(
    r"^(#!|#\s*-\*-\s*coding|['\"]use (client|server|strict)['\"];?$|<\?php)"
)
_COMMENTS = {".py": ("#", '"""', "'''", 'r"""'), ".rb": ("#",), ".php": ("#", "//", "/*")}
_MARKUP = (".vue", ".svelte")


def check_work(
    ctx: StageContext,
    report: DevReport,
    plan: DevPlan | None,
    changes: Mapping[str, str],
    gate: GateResult,
) -> None:
    """Called before the checks of the repository run: they may leave files behind."""
    _check_weakened(ctx, report, changes, gate)
    _check_libraries(ctx, gate)
    _check_new_files(ctx, changes, gate)
    if plan:
        _note_the_plan(plan, changes, gate)


def _check_weakened(
    ctx: StageContext, report: DevReport, changes: Mapping[str, str], gate: GateResult
) -> None:
    """The checks of the repository stay as strict as they were, or you are told why not."""
    # changing those is forbidden, and reported as such
    acceptance = {path for path in changes if ctx.profile.is_acceptance_test(path)}
    found = weakenings(ctx.clone, ctx.run.checkpoint, [ctx.run.spec_dir], skip=acceptance)
    silent = []
    for weakening in found:
        if reason := _declared(weakening, report.changed_checks):
            gate.notes.append(f"{_capital(str(weakening))}. Why: {reason}")
        else:
            silent.append(str(weakening))
    detail = "; ".join(silent)
    if silent:
        detail += ". Take it back, or name it in `changed_checks` with the reason."
    gate.add("no check weakened without a reason", not silent, detail)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _declared(weakening: Weakening, declared: list[ChangedCheck]) -> str:
    """The reason that the report gives for this, or an empty string."""
    for item in declared:
        if PurePosixPath(item.file.strip()).as_posix() != weakening.file:
            continue
        quote, what = " ".join(item.quote.split()), " ".join(weakening.what.split())
        if what and not (quote and (quote in what or what in quote)):
            continue
        if item.why.strip():
            return item.why.strip()
    return ""


def _check_libraries(ctx: StageContext, gate: GateResult) -> None:
    design = ctx.output("tech_design", ctx.run.iterations.get("tech_design", 0), TechDesign)
    if design is None:
        return
    allowed = {normalized(library.name) for library in design.libraries}
    unknown = sorted(new_dependencies(ctx.clone, ctx.run.base_commit) - allowed)
    detail = f"not named by the design: {', '.join(unknown)}" if unknown else ""
    gate.add("new libraries are in the design", not unknown, detail)


def _check_new_files(ctx: StageContext, changes: Mapping[str, str], gate: GateResult) -> None:
    silent = [
        path
        for path, status in sorted(changes.items())
        if status == "A" and PurePosixPath(path).suffix in SOURCE_SUFFIXES
        if not _says_what_it_is_for(path, (ctx.clone / path).read_text("utf-8", errors="replace"))
    ]
    detail = f"no comment at the top of {', '.join(silent)}" if silent else ""
    gate.add("new files say what they are for", not silent, detail)


def _says_what_it_is_for(path: str, text: str) -> bool:
    suffix = PurePosixPath(path).suffix
    comments = _COMMENTS.get(suffix, ("<!--",) if suffix in _MARKUP else ("//", "/*"))
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if line and not _BEFORE_THE_COMMENT.match(line):
            return line.startswith(comments)
    return True  # an empty file, such as an `__init__.py`


def _note_the_plan(plan: DevPlan, changes: Mapping[str, str], gate: GateResult) -> None:
    planned = {PurePosixPath(file).as_posix() for part in plan.slices for file in part.files}
    planned |= {PurePosixPath(test.file).as_posix() for test in plan.tests}
    if untouched := sorted(planned - set(changes)):
        gate.notes.append(f"Planned and not changed: {', '.join(f'`{p}`' for p in untouched)}")
    if unplanned := sorted(set(changes) - planned):
        gate.notes.append(f"Changed and not planned: {', '.join(f'`{p}`' for p in unplanned)}")


def check_planned_tests(
    ctx: StageContext, plan: DevPlan, cases: list[CaseResult], gate: GateResult
) -> None:
    """Every test of the plan is there and, when the test command reports by name, passed."""
    if not plan.tests:
        return
    problems = [problem for test in plan.tests if (problem := _problem(ctx, test, cases))]
    gate.add("every planned test is there and passes", not problems, "; ".join(problems))
    if not cases:
        gate.notes.append(
            "The planned tests were not checked one by one: the `test` command writes no {junit}"
        )


def _problem(ctx: StageContext, test: PlannedTest, cases: list[CaseResult]) -> str:
    file = ctx.clone / test.file
    # pytest names `TestClass::test_x`, and a runner reports the function alone
    name = test.name.split("::")[-1]
    if not file.is_file() or name not in file.read_text(encoding="utf-8", errors="replace"):
        return f"`{name}` is not in {test.file}"
    if not cases:
        return ""
    # with parameters behind it, or behind the blocks around it: "filter > shows the open ones"
    ran = [
        case
        for case in cases
        if case.name == name
        or case.name.startswith(f"{name}[")
        or case.name.endswith((f" > {name}", f" {name}"))
    ]
    if not ran:
        return f"`{name}` did not run: put it where the `test` command of the project finds it"
    if any(case.status != "passed" for case in ran):
        return f"`{name}` did not pass"
    return ""
