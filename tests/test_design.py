"""The Architect's turn: what gate B4 holds it to, when you are asked, and what is kept."""

import json

import pytest

from agent_dev.core.models import DecisionRecord, Finding, GateResult, Progress, Review
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import (
    Blocker,
    Library,
    Service,
    Source,
    StoredData,
    TechDesign,
    Weakness,
)
from agent_dev.target import packages
from agent_dev.target.profile import load_profile
from agent_dev.target.project_files import (
    ARCHITECTURE,
    PRODUCT,
    STANDARDS,
    ProjectReport,
    StandardsChange,
)
from agent_dev.target.workspace import head

STAGE = STAGES["tech_design"]
ANSWERS = EXAMPLES_DIR / "filter-tasks" / "answers"
BLOCKER = {
    "criterion": "AC-5",
    "problem": "A toggle leads back to the start page.",
    "file": "app.py",
    "quote": 'return RedirectResponse("/", status_code=303)',
    "instead": "Let the scope change the route.",
}


def prepared(name):
    return json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def ctx(at_story):
    """A design that is about to be checked, on a story that is there."""
    run = at_story.run
    run.iterations["story"] = 1
    run.progress = Progress()
    clone = at_story.store.clone_dir(run.id)
    run.checkpoint = head(clone)
    at_story.store.save_output(run.id, "story", 1, Story.model_validate(prepared("story")))
    return StageContext(run, at_story.store, load_profile(clone))


def design(change=None):
    result = TechDesign.model_validate(prepared("tech-design"))
    if change:
        change(result)
    return result


def blocked(**changes):
    values = {"verdict": "story_needs_change", "summary": "It cannot be built."}
    return TechDesign(**values, blockers=[Blocker(**{**BLOCKER, **changes})])


def check(ctx, output):
    gate = GateResult(gate="B4", stage="tech_design")
    STAGE.gate(ctx, output, gate)
    return gate


def failures(ctx, output):
    return [found.name for found in check(ctx, output).failures]


def test_the_prepared_designs_pass(ctx):
    assert failures(ctx, design()) == []
    assert failures(ctx, TechDesign.model_validate(prepared("tech-design-blocked"))) == []


@pytest.mark.parametrize(
    ("change", "failed"),
    [
        (lambda d: d.today.clear(), "says what the code does today"),
        (
            lambda d: setattr(d.today[0], "quote", "return render(everything)"),
            "facts about the code are quoted or searched",
        ),
        (lambda d: setattr(d, "approach", " "), "describes the approach"),
        (
            lambda d: setattr(d.interfaces[2], "replaces", "def index() -> str:"),
            "the lines that interfaces replace are there",
        ),
        (lambda d: setattr(d.decisions[0], "id", "D-1"), "decisions numbered AD-1, AD-2, ..."),
        (
            lambda d: setattr(d.decisions[0], "rejected", [" "]),
            "every decision names what it turned down",
        ),
        (lambda d: d.steps[2].criteria.clear(), "every criterion has a step"),
        (lambda d: d.verification.pop(), "every criterion has a way to check it"),
        (lambda d: d.steps[0].criteria.append("AC-9"), "no unknown criteria"),
        (lambda d: setattr(d.files[0], "new", True), "named files exist or are marked as new"),
        (
            lambda d: setattr(d.files[0], "path", "../outside.py"),
            "named files exist or are marked as new",
        ),
        (lambda d: d.steps[0].files.append("other.py"), "steps and files match"),
        (
            lambda d: setattr(d.protections[0], "id", "S-1"),
            "protections numbered SEC-1, SEC-2, ...",
        ),
        (
            lambda d: [step.protections.clear() for step in d.steps],
            "every protection has a step",
        ),
        (lambda d: setattr(d.protections[0], "test", ""), "every protection can be checked"),
        (
            lambda d: setattr(d.entrances[0], "protections", []),
            "every entrance is protected or harmless",
        ),
        (lambda d: d.entrances[0].protections.append("SEC-7"), "no unknown protections"),
        (lambda d: setattr(d.weaknesses[0], "quote", "@app.put"), "holes of today are quoted"),
        (lambda d: d.growth.clear(), "says how far it holds"),
        (lambda d: setattr(d.growth[0], "limit", "a lot of tasks"), "every limit is a number"),
        (
            lambda d: setattr(d.protections[0], "control", "Robust handling of the input."),
            "says what happens, not how good it is",
        ),
        (
            lambda d: d.sources.append(Source(url="https://example.com/x", takeaway="t")),
            "every source was seen",
        ),
    ],
)
def test_gate_b4_catches(ctx, change, failed):
    assert failed in failures(ctx, design(change))


@pytest.mark.parametrize(
    ("output", "failed"),
    [
        (TechDesign(verdict="story_needs_change", summary="s"), "says what stands in the way"),
        (blocked(criterion="AC-9"), "blockers name criteria of the story"),
        (blocked(quote="return nothing"), "blockers are quoted or searched"),
        (blocked(instead=""), "every blocker names a way out"),
    ],
)
def test_a_story_is_only_sent_back_with_proof(ctx, output, failed):
    assert failures(ctx, output) == [failed]


def test_what_was_searched_for_proves_that_it_is_missing(ctx):
    searched = blocked(file="", quote="", searched="a session in app.py and todos.py")
    assert failures(ctx, searched) == []


def test_after_build_it_anyway_only_a_design_is_taken(ctx):
    insisted = {"kind": "design_change", "action": "continue", "label": "Build it anyway"}
    ctx.run.decisions.append(DecisionRecord(stage="tech_design", iteration=1, **insisted))
    assert failures(ctx, blocked()) == ["the design is ready"]


def test_the_architect_changes_nothing(ctx):
    (ctx.clone / "app.py").write_text("changed", encoding="utf-8")
    assert "no files changed" in failures(ctx, design())


def test_a_new_library_is_checked_by_the_program(ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(packages, "problem", lambda *found: asked.append(found) or "no such thing")
    wanted = [
        Library(ecosystem="pypi", name="sanitizer", version="9.9", why="w"),
        Library(ecosystem="other", name="a shell tool", version="1", why="w"),
    ]
    gate = check(ctx, design(lambda d: d.libraries.extend(wanted)))
    assert [found.name for found in gate.failures] == ["new libraries are sound"]
    assert asked == [("pypi", "sanitizer", "9.9")]
    assert gate.notes == ["Not checked by the program: a shell tool 1"]


def outcome(ctx, output, *findings):
    ctx.store.save_output(
        ctx.run.id,
        "review-tech_design",
        1,
        Review(verdict="changes_requested", summary="s", findings=list(findings)),
    )
    return STAGE.outcome(ctx, output, GateResult(gate="B4", stage="tech_design"))


def finding(severity):
    return Finding(severity=severity, file="app.py", quote="def home", comment="It is open.")


def test_a_small_design_asks_you_nothing(ctx):
    assert outcome(ctx, design(), finding("medium")).result == "ready"


@pytest.mark.parametrize(
    ("change", "kind", "said"),
    [
        (lambda d: setattr(d.risks[0], "severity", "high"), "risky", "Open risk:"),
        (
            lambda d: d.libraries.append(Library(ecosystem="npm", name="x", version="1", why="w")),
            "decide",
            "New library: x 1.",
        ),
        (
            lambda d: d.services.append(Service(name="Mailer", sent="titles", when_down="waits")),
            "decide",
            "Outside service: Mailer. It gets: titles",
        ),
        (
            lambda d: d.stored_data.append(
                StoredData(what="A new column.", migration="m", way_back="Drop it.")
            ),
            "decide",
            "Stored data changes:",
        ),
    ],
)
def test_you_are_asked_about_what_is_yours_to_decide(ctx, change, kind, said):
    found = outcome(ctx, design(change))
    assert (found.result, said in found.detail) == (kind, True)


def test_a_serious_finding_of_the_reviewer_is_an_open_risk(ctx):
    found = outcome(ctx, design(), finding("high"))
    assert (found.result, found.detail) == ("risky", "The reviewer: It is open.")


def standards_keeper(*changes):
    """Stands for the call that keeps CODE_STANDARDS.md."""
    asked = []

    def ask(role, part, system_prompt, task, output_model, label):
        asked.append((role, part, system_prompt, task))
        return output_model(standards=list(changes))

    return ask, asked


def rule(text, **values):
    return StandardsChange(action="add", section="structure", text=text, why="w", **values)


def test_architecture_and_backlog_are_kept_without_asking_an_agent(ctx):
    (ctx.clone / "CODE_STANDARDS.md").write_text("# Ours\n", encoding="utf-8")
    fixed = {"severity": "high", "harm": "h", "fixed_by": "SEC-1"}
    closed = Weakness(file="app.py", quote="return render(store.all())", **fixed)
    result = design(lambda d: d.weaknesses.append(closed))

    summary = STAGE.keep(ctx, result, 1, ask=None)

    assert "ARCHITECTURE.md: 2 change(s)" in summary
    rules = [entry.text for entry in ARCHITECTURE.read(ctx.clone)]
    assert any("html.escape" in text for text in rules)
    (hole,) = [entry for entry in PRODUCT.read(ctx.clone) if entry.text.startswith("Security")]
    assert hole.text.startswith("Security (medium): A page of another site")
    assert hole.file == "app.py"
    # a second turn of the same design writes nothing twice, and reports no fault
    assert "left out" not in STAGE.keep(ctx, result, 2, ask=None).replace("0 left out", "")
    assert sum(e.text.startswith("Security") for e in PRODUCT.read(ctx.clone)) == 1


def test_a_story_that_is_sent_back_keeps_nothing(ctx):
    assert STAGE.keep(ctx, blocked(), 1, ask=None) == ""
    assert not (ctx.clone / "ARCHITECTURE.md").exists()
    assert not (ctx.clone / "CODE_STANDARDS.md").exists()


def test_the_standards_are_written_when_there_are_none(ctx):
    ctx.spec.mkdir(parents=True, exist_ok=True)
    (ctx.spec / "02-story.md").write_text("Tasks are filtered.\n", encoding="utf-8")
    ask, asked = standards_keeper(
        rule("Routes hold no rules about tasks.", file="app.py", quote="def home()"),
        rule("One module for one subject.", source="own"),
        rule("Write robust, scalable code.", source="own"),
        rule("Follow the story.", file=f"{ctx.run.spec_dir}/02-story.md", quote="are filtered"),
    )

    summary = STAGE.keep(ctx, design(), 1, ask)

    assert "CODE_STANDARDS.md: 2 change(s), 2 left out" in summary
    ((role, part, prompt, task),) = asked
    assert (role, part) == ("standards", "files")
    assert "# Good code" in prompt and "There is no CODE_STANDARDS.md yet." in task
    text = (ctx.clone / "CODE_STANDARDS.md").read_text(encoding="utf-8")
    assert "Source: proposed by the Architect, 20" in text
    (first, second) = STANDARDS.read(ctx.clone)
    assert (first.id, first.file, second.proposed) == ("C-1", "app.py", True)
    report = ctx.output("knowledge-tech_design", 1, ProjectReport)
    refused = " ".join(report.files[-1].refused)
    assert "it says how good, not what to do" in refused and "how it is going to be" in refused


def test_standards_of_the_repository_are_used_and_no_second_file_is_made(ctx):
    own = ctx.clone / "CODING_STANDARDS.md"
    own.write_text("# Ours\n\nNo globals.\n", encoding="utf-8")
    assert STAGE.keep(ctx, design(), 1, ask=None)  # nothing is missing: nobody is asked

    ask, asked = standards_keeper(rule("Tests go to tests/unit.", source="own"))
    gap = design(lambda d: d.standards.append("Where tests go is not said."))
    STAGE.keep(ctx, gap, 2, ask)

    assert "Where tests go is not said." in asked[0][3]
    assert not (ctx.clone / "CODE_STANDARDS.md").exists()
    text = own.read_text(encoding="utf-8")
    assert "No globals." in text and "**C-1** Tests go to tests/unit." in text


def test_a_rule_whose_proof_is_gone_asks_for_the_standards_again(ctx):
    ask, _ = standards_keeper(rule("The page lists tasks.", file="app.py", quote="def home()"))
    STAGE.keep(ctx, design(), 1, ask)
    (ctx.clone / "app.py").write_text("changed\n", encoding="utf-8")

    ask, asked = standards_keeper()
    STAGE.keep(ctx, design(), 2, ask)

    assert "correct or remove each of them: C-1" in asked[0][3]
