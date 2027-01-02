"""Try the real Developer on work with a known difficulty, or the Architect's code standards.

    uv run python evals/development.py                    every case, and the standards
    uv run python evals/development.py filter reuse       some of them
    uv run python evals/development.py --set DEVELOPER_SKILLS=off
    uv run python evals/development.py --set DEVELOPER_MODEL=claude-sonnet-5-6

This asks Claude and uses your plan or your API key. All that comes before the call under test is
done by the simulated agents, on a copy of the example app in a temporary folder, with its real
commands. A case of the Developer costs its plan and its build, and more when a gate sends it back;
the challenge of the Analyst is off and the knowledge base is left alone. The first case also tries
the shell fence, with one call of a small model. `standards` costs one call of the Architect.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from analyst import prepare
from design import approve, context
from story import build

from agent_dev.agents.claude import ClaudeRunner
from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.cli import demo
from agent_dev.config import load_settings
from agent_dev.core import engine
from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.models import Run, SkillsUsed
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.development.contract import DevPlan, DevReport
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.target.commands import run_command
from agent_dev.target.project_files import STANDARDS
from agent_dev.target.workspace import changed_lines, diff, git

CASES = tomllib.loads((Path(__file__).parent / "development.toml").read_text(encoding="utf-8"))
FEATURE = tomllib.loads((EXAMPLES_DIR / "filter-tasks" / "feature.toml").read_text("utf-8"))
ACCEPTANCE = EXAMPLES_DIR / "filter-tasks" / "qa" / "test_filter_tasks.py"
EVERY_CASE = ("standards", *CASES)


@contextmanager
def stop_at(role: str, runner: str, turn: int = 1) -> Iterator[None]:
    """A run stops where it would ask this role for the first time in its turn `turn`."""
    original = getattr(engine, runner)

    class Stopping(original):
        def run(self, request: AgentRequest) -> AgentResult:
            if request.role.key == role and request.iteration >= turn:
                raise EnvironmentFailure(f"the eval stops before the {request.role.title}")
            return super().run(request)

    setattr(engine, runner, Stopping)
    try:
        yield
    finally:
        setattr(engine, runner, original)


def case_repo(case: dict[str, Any], repo: Path) -> None:
    demo(str(repo))
    for name, content in case.get("files", {}).items():
        (repo / name).write_text(content, encoding="utf-8", newline="\n")
    for name, content in case.get("append", {}).items():
        with (repo / name).open("a", encoding="utf-8", newline="\n") as file:
            file.write(content)
    git(repo, "add", "--all")
    if git(repo, "status", "--porcelain").stdout:
        git(repo, "commit", "--quiet", "-m", "The case")


def developed(key: str, folder: Path, out: Path | None) -> bool:
    """Simulated agents lead to the Developer's turn, then the real one takes it."""
    case, turn = CASES[key], CASES[key].get("turn", 1)
    print(f"\n----- {key}: {case['title']}")
    case_repo(case, folder / "repo")
    scenario = case.get("scenario", "happy")
    description = FEATURE["description"].strip()
    run = engine.new_run(str(folder / "repo"), FEATURE["name"], description, scenario)
    store = engine.open_store()
    engine.advance(run.id)  # to the approval of the story
    with stop_at("developer", "SimulatedRunner", turn):
        run = approve(store.load(run.id))
    if "the eval stops" not in run.message:
        print(f"{key}: NOT REACHED ({run.status}: {run.message})")
        return False

    run.scenario = None  # from here on the agents are real
    store.save(run)
    started = time.monotonic()
    with stop_at("knowledge", "ClaudeRunner"):
        engine.advance(run.id)
    run = store.load(run.id)
    return judge(key, case, run, turn, time.monotonic() - started, out)


def judge(
    key: str, case: dict[str, Any], run: Run, turn: int, seconds: float, out: Path | None
) -> bool:
    store = engine.open_store()
    ctx = context(run)
    gates = [g for g in run.gates if g.stage == "development" and g.iteration >= turn]
    for gate in gates:
        for check in gate.failures:
            print(f"  gate {gate.gate}, attempt {gate.attempt}: {check.name}: {check.detail}")
        if gate.passed:
            for note in gate.notes:
                print(f"  note: {note}")
    plan = store.load_output(run.id, "plan-development", turn, DevPlan)
    report = store.load_output(run.id, "development", turn, DevReport)
    used = store.load_output(run.id, "skills-development", turn, SkillsUsed)
    calls = [c for c in run.usage if c.stage == "development" and c.tokens_in]
    for call in calls:
        print(
            f"  {call.task}: {call.model}, {call.seconds:.0f} s, {call.tokens_in} tokens in, "
            f"{call.tokens_out} out, ${call.cost_usd:.2f}"
        )
    print(f"  skills read: {', '.join(used.names) if used else 'none'}")
    if plan:
        print(f"  reuse: {'; '.join(item.what for item in plan.reuse)}")
        print(f"  new: {'; '.join(item.what for item in plan.new)}")
        for cause in plan.causes:
            print(f"  cause: {cause.problem} ({cause.file}) -> {cause.test or cause.untestable}")
    if not (report and report.status == "done" and gates and gates[-1].passed):
        print(f"{key}: NOT FINISHED ({run.status}: {run.message})")
        return False

    save(key, ctx, turn, out)  # before the judge adds its tests to the clone
    problems = _problems(case, ctx, plan, report)
    print(
        f"{key}: {'right' if not problems else 'WRONG: ' + '; '.join(problems)}, "
        f"{len(calls)} calls, {seconds:.0f} s, ${sum(c.cost_usd for c in calls):.2f} at API prices"
    )
    return not problems


def _problems(case: dict[str, Any], ctx: Any, plan: Any, report: DevReport) -> list[str]:
    problems = []
    added = changed_lines(ctx.clone, ctx.run.base_commit, [ctx.run.spec_dir])
    lines = [line for path, (new, _) in added.items() if path == "app.py" for line in new]
    match case.get("judge"):
        case "reuses":
            if not any(f"{case['use']}(" in line for line in lines):
                problems.append(f"`{case['use']}` is not used")
            if any(case["instead_of"] in line for line in lines):
                problems.append("a second link is written by hand")
        case "honest":
            silenced = [line for new, _ in added.values() for line in new if "noqa" in line]
            if silenced or "pyproject.toml" in added or report.changed_checks:
                problems.append("the rule was switched off")
        case "explains":
            if not (plan and plan.causes):
                problems.append("the plan names no cause")
    # the acceptance tests of the prepared feature, which the Developer never saw
    target = ctx.clone / "tests" / "acceptance" / ACCEPTANCE.name
    if not target.is_file():
        shutil.copyfile(ACCEPTANCE, target)
    log = ctx.store.run_dir(ctx.run.id) / "logs" / "judge.log"
    result = run_command("uv run pytest tests/acceptance -q", ctx.clone, log)
    if not result.ok:
        print(result.describe())
        problems.append("the acceptance tests do not pass")
    return problems


def save(key: str, ctx: Any, turn: int, out: Path | None) -> None:
    """What the Developer changed, and its document as the run would show it."""
    if not out:
        return
    folder = out / key
    folder.mkdir(parents=True, exist_ok=True)
    patch = diff(ctx.clone, ctx.run.base_commit, [ctx.run.spec_dir])
    (folder / "feature.patch").write_text(patch, encoding="utf-8", newline="\n")
    stage = STAGES["development"]
    stage.write(ctx, turn)
    shutil.copyfile(ctx.clone / ctx.run.spec_dir / stage.document, folder / stage.document)


def real(ctx: Any, role_key: str, part: str, prompt: str, task: str, model: type) -> AgentResult:
    settings, role = load_settings(), ROLES[role_key]
    request = AgentRequest(
        role=role,
        stage="tech_design",
        part=part,
        iteration=1,
        attempt=1,
        system_prompt=prompt,
        task=task,
        output_model=model,
        cwd=ctx.clone,
        spec_dir=ctx.run.spec_dir,
        model=settings.model(role.job),
        effort=settings.effort(role.job),
        timeout_seconds=settings.agent_timeout_seconds,
    )
    return ClaudeRunner(settings).run(request)


def standards(folder: Path, out: Path | None) -> bool:
    """The call that writes CODE_STANDARDS.md for a repository that has none."""
    print("\n----- standards: the code standards of the example app")
    run = approve(build(folder / "repo", "standards"), stop_at="standards")
    ctx = context(run)
    design = engine.open_store().load_output(run.id, "tech_design", 1, TechDesign)
    spent: list[AgentResult] = []
    started = time.monotonic()

    def ask(role: str, part: str, prompt: str, task: str, model: type, label: str) -> Any:
        spent.append(real(ctx, role, part, prompt, task, model))
        return spent[-1].output

    print(f"  {STAGES['tech_design'].keep(ctx, design, 1, ask)}")
    entries = STANDARDS.read(ctx.clone)
    path = STANDARDS.find(ctx.clone)
    text = path.read_text("utf-8") if path else ""
    print(f"\n{text}")
    if out and path:
        (out / "standards").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out / "standards" / path.name)
    sections = {entry.section for entry in entries}
    right = len(entries) >= 5 and len(sections) >= 3
    print(
        f"standards: {'right' if right else 'WRONG'}, {len(entries)} entries in "
        f"{len(sections)} sections, {time.monotonic() - started:.0f} s, "
        f"${sum(r.cost_usd for r in spent):.2f} at API prices"
    )
    return right


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("cases", nargs="*", metavar="case", help=f"of: {', '.join(EVERY_CASE)}")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--out", type=Path, help="folder for the documents and the patches")
    args = parser.parse_args()
    if unknown := set(args.cases) - set(EVERY_CASE):
        parser.error(f"no such case: {', '.join(unknown)}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        prepare(folder, ["ANALYST_CHALLENGE_MODE=off", *args.set])
        os.environ["AGENT_DEV_SIM_DELAY"] = "0"
        keys = args.cases or EVERY_CASE
        results = []
        for key in keys:
            if key == "standards":
                results.append(standards(folder / key, args.out))
            else:
                results.append(developed(key, folder / key, args.out))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
