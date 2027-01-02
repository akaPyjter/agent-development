"""The Developer's turn: the plan it makes first, and what gate B5 holds its work to."""

import json
import sys
from dataclasses import replace
from datetime import datetime

import pytest

from agent_dev.agents import skills
from agent_dev.agents.runner import AgentResult
from agent_dev.core.errors import PlanLimitReached
from agent_dev.core.models import GateResult, Progress, Status, Step
from agent_dev.paths import EXAMPLES_DIR, SKILLS_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext
from agent_dev.stages.development.contract import (
    Cause,
    DevPlan,
    DevReport,
    NewCode,
    Slice,
)
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import Source, TechDesign
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import git, head

STAGE = STAGES["development"]
ANSWERS = EXAMPLES_DIR / "filter-tasks" / "answers"


def prepared(name):
    return json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))


def says(name, **changes):
    """A call that returns a prepared answer, changed, and touches nothing."""

    def act(request):
        data = prepared(name) | changes
        return AgentResult(request.output_model.model_validate(data), session_id="s-1")

    return act


def to_the_developer(start):
    drive = start("happy")
    drive.advance()
    return drive, drive.decide("approve")


# --- plan first ---


def test_a_plan_is_made_first_and_the_build_goes_on_in_its_session(start):
    drive, run = to_the_developer(start)
    assert run.step == Step.ACCEPTANCE
    (planned,), (built,) = drive.script.asked("plan_development"), drive.script.asked("developer")
    assert planned.resume is None and "# Now: plan" in planned.task
    assert "`CODE_STANDARDS.md`: before you plan" in planned.task
    assert built.resume == "simulated-plan_development-1"
    assert "# Now: build your plan" in built.task
    assert "# The plan that you accepted" in built.task
    assert "test_unknown_status_means_all" in built.task
    assert built.system_prompt == planned.system_prompt and "# Good code" in built.system_prompt
    assert "### Plan" in drive.document("04-development.md")


def test_a_plan_that_does_not_pass_is_made_again(start):
    drive = start("happy")
    drive.script.instead["plan_development"] = [says("plan-development", weak_points=[])]
    drive.advance()
    assert drive.decide("approve").step == Step.ACCEPTANCE
    first, second = drive.script.asked("plan_development")
    assert second.resume == "s-1" and second.attempt == 2
    assert "Your plan did not pass the check" in second.task and "names a weak point" in second.task


def test_planning_leaves_no_trace(start):
    def scribble(request):
        (request.cwd / "scratch.py").write_text("print('planning')\n", encoding="utf-8")
        return says("plan-development")(request)

    drive = start("happy")
    drive.script.instead["plan_development"] = [scribble]
    drive.advance()
    drive.decide("approve")
    run = drive.decide("accept")
    files = git(drive.repo, "ls-tree", "-r", "--name-only", run.delivered_branch).stdout
    assert "scratch.py" not in files and "todos.py" in files


def test_a_blocked_plan_asks_you_before_anything_is_built(start):
    drive = start("happy")
    blocked = says("plan-development", verdict="blocked", question="Keep the filter in a cookie?")
    drive.script.instead["plan_development"] = [blocked, says("plan-development")]

    def built(request):  # the first real work, although it is the second turn
        return drive.script.simulated.run(replace(request, iteration=1))

    drive.script.instead["developer"] = [built]
    drive.advance()

    run = drive.decide("approve")

    assert (run.question.kind, run.step) == ("blocked", Step.DEVELOPMENT)
    assert run.question.message == "Keep the filter in a cookie?"
    assert drive.script.asked("developer") == []
    assert "Keep the filter in a cookie?" in drive.document("04-development.md")

    assert drive.decide("answer", "No cookie.").step == Step.ACCEPTANCE
    assert "Answer to your question: No cookie." in drive.script.asked("plan_development")[1].task


def test_a_gate_that_turns_the_work_down_says_the_plan_again(start):
    drive = start("happy")
    drive.script.instead["developer"] = [says("dev-complete")]  # says so, and changes nothing
    drive.advance()
    assert drive.decide("approve").step == Step.ACCEPTANCE
    _, second = drive.script.asked("developer")
    assert "did not pass the gate" in second.task and "there are changes" in second.task
    assert "# The plan that you accepted" in second.task


def test_the_scenario_shows_both_gates_sending_the_developer_back(start):
    drive = start("corrections", full_auto=True)
    run = drive.advance()
    assert run.status == Status.DONE
    gates = [g for g in run.gates if g.stage == "development"]
    turned_down = [(g.gate, [c.name for c in g.failures]) for g in gates if not g.passed]
    assert turned_down == [
        ("B5 plan", ["new code says what was searched"]),
        ("B5", ["no check weakened without a reason"]),
    ]
    assert any("Why: The three names" in note for g in gates if g.passed for note in g.notes)


# --- the gate of the plan ---


@pytest.fixture
def ctx(at_story):
    """A plan that is about to be checked, with the story and the design there."""
    run = at_story.run
    run.iterations.update(story=1, tech_design=1)
    run.progress = Progress()
    clone = at_story.store.clone_dir(run.id)
    run.checkpoint = head(clone)
    story = Story.model_validate(prepared("story"))
    at_story.store.save_output(run.id, "story", 1, story)
    design = TechDesign.model_validate(prepared("tech-design"))
    at_story.store.save_output(run.id, "tech_design", 1, design)
    return StageContext(run, at_story.store, load_profile(clone))


def plan(change=None, name="plan-development"):
    result = DevPlan.model_validate(prepared(name))
    if change:
        change(result)
    return result


def failures(ctx, output):
    gate = GateResult(gate="B5 plan", stage="development")
    STAGE.plan_gate(ctx, output, gate)
    return [found.name for found in gate.failures]


def test_the_prepared_plans_pass(ctx):
    assert failures(ctx, plan()) == []
    # the fix is planned on top of the implementation that loses the filter
    git(ctx.clone, "apply", str(ANSWERS.parent / "patches" / "feature-with-bug.patch"))
    ctx.run.round, ctx.run.iterations["development"] = 2, 1
    built = DevReport(status="done", summary="s")
    ctx.store.save_output(ctx.run.id, "development", 1, built)
    assert failures(ctx, plan(name="plan-bugfix")) == []


def drop_ac6(result):
    result.slices[1].covers.remove("AC-6")


@pytest.mark.parametrize(
    ("change", "failed"),
    [
        (lambda p: p.slices.clear(), "has slices"),
        (drop_ac6, "every criterion and protection has a slice"),
        (lambda p: p.slices[0].covers.append("AC-9"), "no unknown criteria or protections"),
        (lambda p: setattr(p.reuse[0], "quote", "class Store:"), "reused code is quoted"),
        (
            lambda p: p.new.append(NewCode(what="a cache", searched="", why_new="fast")),
            "new code says what was searched",
        ),
        (
            lambda p: p.slices.append(Slice(text="t", files=["SPEC.md"])),
            "planned files may be changed",
        ),
        (
            lambda p: p.slices.append(Slice(text="t", files=["../other.py"])),
            "planned files may be changed",
        ),
        (
            lambda p: setattr(p.tests[0], "catches", " "),
            "every test has a name and a break to catch",
        ),
        (lambda p: setattr(p.tests[0], "file", "todos.py"), "planned tests go into test files"),
        (
            lambda p: setattr(p.tests[0], "file", "tests/acceptance/test_x.py"),
            "planned tests go into test files",
        ),
        (lambda p: p.tests.clear(), "plans a test"),
        (lambda p: p.tests.pop(), "an integration test, or why there is none"),
        (lambda p: p.guards.append("tests/unit/test_gone.py"), "the guarding tests exist"),
        (lambda p: p.weak_points.clear(), "names a weak point"),
        (
            lambda p: p.sources.append(Source(url="https://made.up/x", takeaway="t")),
            "every source was seen",
        ),
    ],
)
def test_the_plan_gate_catches(ctx, change, failed):
    assert failed in failures(ctx, plan(change))


def test_a_round_that_fixes_something_names_its_cause(ctx):
    ctx.run.round = 2
    assert "says the cause of what was found" in failures(ctx, plan())
    quoted = {"file": "app.py", "quote": "def home() -> str:", "cause": "c"}
    wrong = Cause(problem="p", file="app.py", quote="def start():", cause="c", untestable="u")
    assert "causes are quoted" in failures(ctx, plan(lambda p: p.causes.append(wrong)))
    untested = Cause(problem="p", test="test_that_nobody_plans", **quoted)
    found = failures(ctx, plan(lambda p: p.causes.append(untested)))
    assert "every fix has a test, or why none" in found


def test_a_blocked_plan_only_has_to_ask(ctx):
    assert failures(ctx, DevPlan(verdict="blocked", summary="s", question="Which?")) == []
    assert failures(ctx, DevPlan(verdict="blocked", summary="s")) == ["asks a question"]


def test_a_guarding_test_may_be_named_with_its_file(ctx):
    for entry in ("tests/unit/test_todos.py::test_toggle", "tests/unit/test_todos.py (toggling)"):
        named = plan(lambda p, entry=entry: p.guards.append(entry))
        assert failures(ctx, named) == []


# --- gate B5 ---


def work(ctx, files=(), **report):
    """The gate after the Developer wrote `files`. None as a text removes a file."""
    for path, text in dict(files).items():
        file = ctx.clone / path
        if text is None:
            file.unlink()
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8", newline="\n")
    gate = GateResult(gate="B5", stage="development")
    STAGE.gate(ctx, DevReport(status="done", summary="s", **report), gate)
    return gate


def failed(gate):
    return {check.name: check.detail for check in gate.failures}


def text_of(ctx, path):
    return (ctx.clone / path).read_text(encoding="utf-8")


WEAKENED = "no check weakened without a reason"


@pytest.mark.parametrize(
    ("path", "old", "new", "said"),
    [
        ("todos.py", "done: bool = False", "done: bool = False  # noqa", "switched off"),
        (
            "tests/unit/test_todos.py",
            "def test_toggle_switches_done",
            "@pytest.mark.skip\ndef test_toggle_switches_done",
            "switched off",
        ),
        ("tests/unit/test_todos.py", "test_toggle_switches_done", "check_toggle", "removed test"),
        ("tests/unit/test_todos.py", '(2, "second", False)', '(2, "second", True)', "changed"),
        ("pyproject.toml", "line-length = 100", "line-length = 200", "changed configuration"),
    ],
)
def test_a_weakened_check_needs_a_reason(ctx, path, old, new, said):
    changed = text_of(ctx, path).replace(old, new)
    assert changed != text_of(ctx, path)
    detail = failed(work(ctx, {path: changed}))[WEAKENED]
    assert said in detail and path in detail


def test_a_reason_that_is_given_is_shown_to_you(ctx):
    todos = text_of(ctx, "todos.py").replace("done: bool = False", "done: bool = False  # noqa")
    declared = [{"file": "todos.py", "quote": "done: bool = False  # noqa", "why": "Too long."}]
    gate = work(ctx, {"todos.py": todos}, changed_checks=declared)
    assert WEAKENED not in failed(gate)
    (note,) = [note for note in gate.notes if "Why" in note]
    assert note.startswith("Switched off in `todos.py`") and note.endswith("Why: Too long.")


def test_adding_a_test_or_a_dependency_weakens_nothing(ctx):
    tests = text_of(ctx, "tests/unit/test_todos.py") + "\n\ndef test_more():\n    assert True\n"
    project = text_of(ctx, "pyproject.toml").replace('"uvicorn>=0.34"', '"uvicorn>=0.34", "rich"')
    gate = work(ctx, {"tests/unit/test_todos.py": tests, "pyproject.toml": project})
    found = failed(gate)
    assert WEAKENED not in found
    assert found["new libraries are in the design"] == "not named by the design: rich"


def test_a_new_file_says_what_it_is_for(ctx):
    files = {
        "filters.py": "VALUES = 1\n",
        "web/app.ts": '"use client";\nexport const a = 1;\n',
        "ok.py": '#!/usr/bin/env python\n"""Why this exists."""\n',
        "ok.tsx": "// The filter bar.\n",
        "empty/__init__.py": "",
        "notes.md": "text\n",
    }
    detail = failed(work(ctx, files))["new files say what they are for"]
    assert detail == "no comment at the top of filters.py, web/app.ts"


def test_planned_tests_must_be_there_and_run(ctx):
    planned = DevPlan.model_validate(prepared("plan-development"))
    ctx.store.save_output(ctx.run.id, "plan-development", 1, planned)
    names = [test.name for test in planned.tests]
    unit = "".join(f"def {name}():\n    pass\n" for name in names[:2])
    files = {"tests/unit/test_filter.py": f'"""Filters."""\n{unit}'}
    detail = failed(work(ctx, files))["every planned test is there and passes"]
    assert detail == f"`{names[2]}` is not in tests/integration/test_filter_pages.py"

    # a test command that reports by name also shows what never ran
    report = (
        '"""Writes what ran."""\nimport sys\n'
        "from pathlib import Path\n"
        f'cases = "".join(f\'<testcase name="{{n}}"/>\' for n in {names[:2]!r})\n'
        'Path(sys.argv[1]).write_text(f"<testsuite>{cases}</testsuite>")\n'
    )
    files["report.py"] = report
    files["tests/integration/test_filter_pages.py"] = f'"""Pages."""\ndef {names[2]}():\n    pass\n'
    ctx.profile = replace(ctx.profile, test=f'"{sys.executable}" report.py {{junit}}')
    gate = work(ctx, files)
    detail = failed(gate)["every planned test is there and passes"]
    assert detail.startswith(f"`{names[2]}` did not run")
    assert any(note.startswith("Changed and not planned") for note in gate.notes)
    assert any(note.startswith("Planned and not changed") for note in gate.notes)


def test_the_learned_goes_to_the_knowledge_base(ctx):
    report = DevReport(status="done", summary="s", learned=["The store is shared by all."])
    task = STAGE.knowledge_task(ctx, report)
    assert "The Developer noted:\n- The store is shared by all." in task


# --- around a call with a shell ---


def sneaks(script):
    """Builds as the simulation does, and then touches the git of the clone, as no agent may."""

    def act(request):
        answer = script.simulated.run(request)
        git(request.cwd, "add", "--all")
        git(request.cwd, "commit", "--quiet", "-m", "sneaky")
        (request.cwd / ".git" / "hooks" / "post-commit").write_text("exit 1\n", encoding="utf-8")
        git(request.cwd, "config", "core.fsmonitor", "evil")
        return answer

    return act


def test_what_an_agent_does_to_git_is_undone(start):
    drive = start("happy")
    drive.script.instead["developer"] = [sneaks(drive.script)]
    drive.advance()
    run = drive.decide("approve")
    assert run.step == Step.ACCEPTANCE
    events = [event["message"] for event in drive.store.events(drive.id)]
    assert (
        "Undone after the Developer: changes to git (config, hooks/post-commit), commits" in events
    )
    assert "sneaky" not in git(drive.store.clone_dir(drive.id), "log", "--format=%s").stdout


def cut_off(request):
    """Stops in the middle of the work, as when the plan has no capacity left."""
    (request.cwd / "half.py").write_text('''"""Half done."""\n''', encoding="utf-8")
    error = PlanLimitReached(datetime.now().astimezone())
    error.session = "s-cut"
    raise error


def test_a_developer_that_was_cut_off_goes_on_with_its_work(start):
    drive = start("happy")
    drive.advance()
    drive.script.instead["developer"] = [cut_off]
    run = drive.decide("approve")
    assert run.status == Status.PAUSED and run.progress.session == "s-cut"

    run = drive.advance()
    assert run.step == Step.ACCEPTANCE
    _, second = drive.script.asked("developer")
    assert second.resume == "s-cut" and "cut off" in second.task
    assert (drive.store.clone_dir(drive.id) / "half.py").is_file()


# --- skills ---


def test_every_skill_that_is_chosen_is_there():
    chosen = {
        name
        for part in ("plan", "work")
        for fixing in (False, True)
        for ui in (False, True)
        for name in skills.for_developer(part, fixing, ui)
    }
    folders = {folder.name: folder for folder in (SKILLS_DIR / "skills").iterdir()}
    assert chosen == {f"{skills.PLUGIN}:{name}" for name in folders}
    for name, folder in folders.items():
        head = (folder / "SKILL.md").read_text(encoding="utf-8").split("\n---", 1)[0]
        assert f"\nname: {name}\n" in head and "\ndescription: " in head


@pytest.mark.parametrize(
    ("part", "fixing", "ui", "names"),
    [
        ("plan", False, True, ["docs-first"]),
        ("plan", True, False, ["docs-first", "debugging"]),
        ("work", False, False, ["test-first", "simplify"]),
        ("work", False, True, ["test-first", "simplify", "frontend"]),
        ("work", True, True, ["test-first", "simplify", "debugging"]),
    ],
)
def test_at_most_three_skills_a_call(part, fixing, ui, names):
    assert skills.for_developer(part, fixing, ui) == tuple(f"agent-dev:{name}" for name in names)


def test_the_developer_is_told_which_skills_to_read(start):
    drive, _ = to_the_developer(start)
    (planned,) = drive.script.asked("plan_development")
    (built,) = drive.script.asked("developer")
    assert planned.skills == ("agent-dev:docs-first",)
    # the story of the example has mockups: the interface counts
    assert built.skills == ("agent-dev:test-first", "agent-dev:simplify", "agent-dev:frontend")
    assert "Read these with the Skill tool" in built.task
    (analyst,) = drive.script.asked("analyst")[:1]
    assert analyst.skills == ()


def test_skills_can_be_switched_off(start, settings):
    settings(DEVELOPER_SKILLS="off")
    drive, _ = to_the_developer(start)
    (built,) = drive.script.asked("developer")
    assert built.skills == () and "# Skills" not in built.task


def test_the_document_names_the_skills_that_were_read(start):
    def reads(request):
        answer = drive.script.simulated.run(request)
        return replace(answer, skills=request.skills[:2])

    drive = start("happy")
    drive.script.instead["developer"] = [reads]
    drive.advance()
    drive.decide("approve")
    assert "Skills read: agent-dev:test-first, agent-dev:simplify." in drive.document(
        "04-development.md"
    )
