"""Step 0 (gate B0): is the repository fit to work on? Clone it and check it before any agent."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.flow import Outcome
from agent_dev.core.models import (
    AnswerField,
    Check,
    DecisionRecord,
    EarlierTests,
    GateResult,
    Run,
    Status,
)
from agent_dev.core.store import Store
from agent_dev.stages.base import StageContext
from agent_dev.stages.checks import CODE_CHECKS, run_acceptance, run_checks
from agent_dev.target.commands import run_command
from agent_dev.target.profile import (
    PROFILE_FILE,
    Profile,
    ProfileError,
    load_profile,
    write_profile,
)
from agent_dev.target.suggest import ASKED, suggest
from agent_dev.target.workspace import (
    absorb_setup_changes,
    clone,
    commit_all,
    copy_untracked,
    drop_noise,
    git,
    head,
    inspect_repo,
    remove_clone,
    spec_numbers,
    start_branch,
)

BASELINE_CHECKS = (*CODE_CHECKS, "acceptance")
_QUESTIONS = {  # one for each of `ASKED`
    "setup": ("Which command installs what the project needs?", "It runs once, in a fresh copy."),
    "lint": ("Which command checks the code?", "Linters and type checks."),
    "build": ("Which command builds the application?", ""),
    "test": (
        "Which command runs the tests?",
        "{junit} stands for a file for the results, one by one: with it, every planned test is "
        "checked.",
    ),
}
_LEAVE_OUT = "none"


def slugify(text: str, limit: int = 40) -> str:
    plain = text.replace("ł", "l").replace("Ł", "L")
    plain = unicodedata.normalize("NFKD", plain).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:limit].rstrip("-")
    return slug or "feature"


def _spec_dir(run: Run, store: Store, repo: Path) -> str:
    used = spec_numbers(repo)
    for other in store.list_runs():
        if other.id != run.id and other.repo == run.repo and other.status != Status.ABANDONED:
            if match := re.match(r"docs/specs/(\d+)-", other.spec_dir):
                used.add(int(match.group(1)))
    return f"docs/specs/{max(used, default=0) + 1:03d}-{run.branch.removeprefix('feature/')}"


def run_preflight(run: Run, store: Store) -> Outcome:
    iteration = run.iterations.get("start", 0) + 1
    run.iterations["start"] = iteration
    gate = GateResult(gate="B0", stage="start", iteration=iteration)
    run.gates.append(gate)

    def failed() -> Outcome:
        lines = [f"{check.name}: {check.detail}".rstrip(": ") for check in gate.failures]
        return Outcome("gate_failed", "\n".join(lines))

    state = inspect_repo(Path(run.repo))
    gate.add("the repository has a commit", bool(state.commit), "commit something first")
    if not state.commit:
        return failed()
    if state.dirty and not run.dirty_ok:
        return Outcome("dirty", "\n".join(state.dirty[:30]))
    if state.dirty:
        gate.notes.append(f"{len(state.dirty)} uncommitted change(s) left out")

    clone_dir = store.clone_dir(run.id)
    remove_clone(clone_dir)
    clone(state.root, clone_dir, state)
    start_branch(clone_dir, run.branch)
    run.base_branch, run.base_commit = state.branch, head(clone_dir)
    run.spec_dir = run.spec_dir or _spec_dir(run, store, state.root)

    asked = not run.scenario and not (clone_dir / PROFILE_FILE).is_file()
    if asked:
        if (answer := _answer(run)) is None:
            return _ask_commands(run, clone_dir)
        if commands := _confirmed(answer):
            write_profile(clone_dir, commands)
            commit_all(clone_dir, f"agent-dev: how to check this repository (run {run.id})")
            gate.notes.append(f"`{PROFILE_FILE}` with your commands is part of the branch")

    try:
        profile = load_profile(clone_dir)
    except ProfileError as error:
        gate.add("the profile can be read", False, str(error))
        return failed()
    if run.scenario:
        example = profile.reference_feature is not None
        detail = "" if example else "create the example app with `agent-dev demo`"
        gate.add("simulation runs on the example app", example, detail)
        if not example:
            return failed()

    ctx = StageContext(run, store, profile)
    refused = copy_untracked(state.root, clone_dir, profile.copy)
    if profile.copy:
        detail = f"not a file of the repository: {', '.join(refused)}" if refused else ""
        gate.add("the files that the profile names were copied", not refused, detail)
        if refused:
            return failed()
    if profile.setup:
        result = run_command(profile.setup, clone_dir, ctx.log_path("setup"))
        if not result.ok and asked:  # you, or full auto, typed the command: you can change it
            return _ask_commands(run, clone_dir, f"Setup failed: {result.describe()}")
        if not result.ok:
            raise EnvironmentFailure(f"Setup failed: {result.describe()}")
        gate.checks.append(Check(name="setup", status="pass", detail=result.describe()))
        if left_out := absorb_setup_changes(clone_dir):
            gate.notes.append(f"Files made by setup stay out of the branch: {', '.join(left_out)}")
    else:
        gate.checks.append(Check(name="setup", status="not_configured"))

    run_checks(ctx, gate)
    _baseline_acceptance(ctx, gate, profile)
    drop_noise(clone_dir, keep={}, since="HEAD")

    if gate.passed:
        return Outcome("passed")
    if all(check.name in BASELINE_CHECKS for check in gate.failures):
        return Outcome("baseline_red", "\n".join(f"{c.name}: {c.detail}" for c in gate.failures))
    return failed()


def _answer(run: Run) -> DecisionRecord | None:
    """What you last said about the commands, unless you asked to check again since then."""
    for decision in reversed(run.decisions):
        if decision.stage == "start" and decision.action == "retry":
            return None
        if decision.kind == "profile":
            return decision
    return None


def _confirmed(answer: DecisionRecord) -> dict[str, str]:
    if answer.action != "use":
        return {}
    commands = {}
    for name in ASKED:
        # typed on several lines, they are steps of one command
        lines = [line.strip() for line in answer.answers.get(name, "").splitlines()]
        command = " && ".join(filter(None, lines))
        if command and command.lower() != _LEAVE_OUT:
            commands[name] = command
    return commands


def _ask_commands(run: Run, clone_dir: Path, problem: str = "") -> Outcome:
    """The repository has no profile: propose one from its files, or what you said last time."""
    suggestion = suggest(clone_dir)
    said = next((d.answers for d in reversed(run.decisions) if d.kind == "profile"), {})
    fields = []
    for name in ASKED:
        text, why = _QUESTIONS[name]
        offered = (said.get(name, ""), suggestion.commands.get(name, ""))
        options = list(dict.fromkeys(filter(None, offered)))
        default = options[0] if options else ""
        fields.append(AnswerField(id=name, text=text, why=why, options=options, default=default))
    source = f"is proposed from {', '.join(suggestion.found)}"
    if not suggestion.found:
        source = "is yours to say: there is no pyproject.toml or package.json to propose it from"
    detail = (
        f"This repository has no `{PROFILE_FILE}`, so how to check it {source}. Confirm each "
        f"command, write your own, or write `{_LEAVE_OUT}` to do without it. They are saved as "
        f"`{PROFILE_FILE}` on the branch of this run."
    )
    if problem:
        detail = f"{problem}\n\n{detail}"
    return Outcome("no_profile", detail, fields=tuple(fields))


def _baseline_acceptance(ctx: StageContext, gate: GateResult, profile: Profile) -> None:
    tracked = git(ctx.clone, "ls-files").stdout.splitlines()
    if profile.acceptance and not any(profile.is_acceptance_test(path) for path in tracked):
        detail = "there are no acceptance tests yet"
        gate.checks.append(Check(name="acceptance", status="skipped", detail=detail))
        return
    check, cases = run_acceptance(ctx)
    gate.checks.append(check)
    earlier = EarlierTests(tests=sorted({case.test for case in cases}))
    ctx.store.save_output(ctx.run.id, "tests-start", gate.iteration, earlier)
