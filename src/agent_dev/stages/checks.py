"""Run the target repository's own checks and turn the results into gate checks."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from xml.etree import ElementTree

from agent_dev.core.models import Check, GateResult
from agent_dev.stages.base import StageContext
from agent_dev.target.commands import (
    CaseResult,
    CommandResult,
    app_server,
    free_port,
    read_junit,
    run_command,
)

CODE_CHECKS = ("lint", "build", "test")


def _not_run(ctx: StageContext, name: str) -> Check | None:
    if name in ctx.run.skipped_checks:
        return Check(name=name, status="skipped", detail="you chose to skip it for this run")
    if not getattr(ctx.profile, name):
        return Check(name=name, status="not_configured", detail="no command in .agent-dev.toml")
    return None


def run_checks(
    ctx: StageContext, gate: GateResult, names: tuple[str, ...] = CODE_CHECKS
) -> list[CaseResult]:
    """Returns what the tests reported one by one, when the `test` command writes {junit}."""
    cases: list[CaseResult] = []
    for name in names:
        if check := _not_run(ctx, name):
            gate.checks.append(check)
            continue
        command, reports = _with_reports(ctx, getattr(ctx.profile, name))
        result = run_command(command, ctx.clone, ctx.log_path(name))
        gate.add(name, result.ok, result.describe())
        if name == "test":
            cases = [case for report in reports for case in _read_report(report)]
    return cases


def _with_reports(ctx: StageContext, command: str) -> tuple[str, list[Path]]:
    """A file of its own for every {junit}: a command may run more than one test runner."""
    folder = ctx.store.run_dir(ctx.run.id) / "logs"
    reports: list[Path] = []
    while "{junit}" in command:
        reports.append(folder / f"{time.time_ns()}-{len(reports)}-tests.xml")
        command = command.replace("{junit}", subprocess.list2cmdline([str(reports[-1])]), 1)
    return command, reports


def _read_report(report: Path) -> list[CaseResult]:
    try:
        return read_junit(report) if report.is_file() else []
    except ElementTree.ParseError:  # the run broke while writing it; the command says more
        return []


def run_acceptance(ctx: StageContext) -> tuple[Check, list[CaseResult]]:
    """Run the acceptance tests against the running application. Evidence comes from JUnit XML."""
    if check := _not_run(ctx, "acceptance"):
        return check, []
    command = ctx.profile.acceptance
    if "{junit}" not in command:
        detail = "the acceptance command must write its results to {junit}"
        return Check(name="acceptance", status="fail", detail=detail), []

    junit = ctx.store.run_dir(ctx.run.id) / "logs" / f"{time.time_ns()}-junit.xml"

    def execute(url: str, port: int) -> CommandResult:
        values = {
            "{junit}": subprocess.list2cmdline([str(junit)]),
            "{url}": url,
            "{port}": str(port),
        }
        filled = command
        for key, value in values.items():
            filled = filled.replace(key, value)
        env = {"AGENT_DEV_URL": url, "AGENT_DEV_PORT": str(port)} if url else {}
        return run_command(filled, ctx.clone, ctx.log_path("acceptance"), env)

    port = free_port()
    if ctx.profile.run:
        with app_server(ctx.profile.run, ctx.clone, port, ctx.log_path("app")) as url:
            result = execute(url, port)
    else:
        result = execute("", port)

    cases = read_junit(junit) if junit.is_file() else []
    bad = [case for case in cases if case.status != "passed"]
    ok = result.ok and bool(cases) and not bad
    detail = f"{len(cases) - len(bad)} of {len(cases)} tests passed"
    if not ok:
        lines = [f"{case.status}: {case.name} {case.message}".strip() for case in bad]
        detail += "\n" + ("\n".join(lines) or result.describe())
    return Check(name="acceptance", status="pass" if ok else "fail", detail=detail), cases
