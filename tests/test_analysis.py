"""What the gate of the analysis lets through, and what its passes are told."""

import pytest

from agent_dev.config import load_settings
from agent_dev.core.models import GateResult
from agent_dev.stages import STAGES
from agent_dev.stages.analysis.contract import (
    AnalysisPass,
    CheckReport,
    Correction,
    Draft,
    Example,
    Fact,
    FinalAnalysis,
    Objection,
    OpenQuestion,
    Resolution,
    Rule,
    Ruling,
    StoryBrief,
)
from agent_dev.stages.base import StageContext
from agent_dev.stages.wording import vague
from agent_dev.target.knowledge import KnowledgeChange
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import head

STAGE = STAGES["analysis"]


@pytest.fixture
def ctx(at_story):
    """An analysis that is about to begin, in the clone of a run."""
    run = at_story.run
    run.iterations.pop("analysis")
    run.progress = None
    clone = at_story.store.clone_dir(run.id)
    run.checkpoint = head(clone)
    return StageContext(run, at_story.store, load_profile(clone))


def story(**changes):
    values = {
        "title": "t",
        "user_story": "As a, I want, so that",
        "problem": "p",
        "today": [Fact(text="Lists every task", file="app.py", quote="return render(store.all())")],
        "rules": [rule("Open tasks come first.")],
        "in_scope": ["a"],
        "out_of_scope": ["b"],
    }
    return StoryBrief(**{**values, **changes})


def rule(text, then="Milk is the first task"):
    return Rule(id="R-1", text=text, examples=[Example(given="g", when="w", then=then)])


def draft(**changes):
    return Draft(**{"verdict": "go", "summary": "s", "story": story(), **changes})


def keep(ctx, answer):
    """Store a pass as the engine does after its turn."""
    kept = STAGE.collect(ctx, answer, "model")
    number = ctx.run.iterations.get("analysis", 0) + 1
    ctx.store.save_output(ctx.run.id, "analysis", number, kept)
    ctx.run.iterations["analysis"] = number
    STAGE.write(ctx, number)
    return kept


def failures(ctx, answer):
    gate = GateResult(gate="B1", stage="analysis")
    STAGE.gate(ctx, STAGE.collect(ctx, answer, "model"), gate)
    return {check.name: check.detail for check in gate.failures}


def correction(severity="major", quote="Open tasks come first."):
    return Correction(
        severity=severity,
        file="docs/specs/001-filter-tasks-by-status/01-analysis.md",
        quote=quote,
        problem="p",
        consequence="c",
        proposal="x",
    )


def test_a_good_draft_passes(ctx):
    assert failures(ctx, draft()) == {}


@pytest.mark.parametrize(
    ("changes", "failure"),
    [
        ({"story": None}, "describes the story"),
        ({"objections": [Objection(severity="major", text="x")]}, "no major objection with 'go'"),
        ({"verdict": "reject", "story": None}, "says why"),
        ({"verdict": "too_big", "split": ["one"]}, "proposes at least two parts"),
    ],
)
def test_a_verdict_has_to_fit_the_rest(ctx, changes, failure):
    assert failure in failures(ctx, draft(**changes))


@pytest.mark.parametrize(
    ("changes", "failure"),
    [
        (
            {"today": [Fact(text="Sorts", file="app.py", quote="sorted(tasks)")]},
            "facts about the application are quoted or searched",
        ),
        (
            {"today": [Fact(text="Has no login")]},
            "facts about the application are quoted or searched",
        ),
        ({"rules": [rule("It is easy to use.")]}, "rules and results can be checked"),
        ({"rules": [rule("a", "Milk is shown properly")]}, "rules and results can be checked"),
        ({"rules": [rule("a"), rule("b")]}, "every rule has its own number"),
    ],
)
def test_a_weak_story_does_not_pass(ctx, changes, failure):
    assert failure in failures(ctx, draft(story=story(**changes)))


def test_words_of_the_application_itself_may_be_vague(ctx):
    quoting = rule('The text "Enter a proper name" is shown.')
    nothing = Fact(text="Has no login", searched="login and session in app.py")
    assert failures(ctx, draft(story=story(rules=[quoting], today=[nothing]))) == {}


@pytest.mark.parametrize("marks", ['""', "''", "“”", "„”", "„“", "‘’", "‚’", "«»", "‹›"])
def test_the_application_is_quoted_in_the_marks_of_any_language(marks):
    text = f"It shows {marks[0]}Enter a proper name{marks[1]}."
    assert vague([text]) == []
    assert vague([f"{text} The users’ list is sorted properly."])


def test_a_question_needs_a_recommendation_from_its_own_options(ctx):
    asked = OpenQuestion(id="Q-1", question="?", why="w", options=["a", "b"], recommended="c")
    assert "the recommended answer is one of the options" in failures(ctx, draft(questions=[asked]))


def test_only_the_draft_has_room_for_questions():
    assert "questions" in Draft.model_fields
    assert "questions" not in CheckReport.model_fields | FinalAnalysis.model_fields


def test_corrections_without_a_real_quote_do_not_reach_the_last_pass(ctx):
    keep(ctx, draft())
    report = CheckReport(
        summary="s",
        corrections=[correction(quote="not in the document"), correction()],
        another_check=False,
    )
    kept = keep(ctx, report)
    assert list(kept.corrections) == ["2.1"] and len(kept.dropped) == 1
    assert "Confirm or refute these major corrections of it: 2.1." in STAGE.task(ctx)


def test_a_second_check_has_to_rule_on_what_the_first_one_found(ctx):
    keep(ctx, draft())
    keep(ctx, CheckReport(summary="s", corrections=[correction()], another_check=False))
    silent = CheckReport(summary="s", another_check=False)
    assert failures(ctx, silent) == {"rules on every major correction it was given": "2.1"}
    ruling = Ruling(correction="2.1", ruling="refuted", reason="r")
    assert failures(ctx, silent.model_copy(update={"rulings": [ruling]})) == {}
    vague = CheckReport(summary="s", rulings=[ruling], another_check=True)
    assert "says what another check should look at" in failures(ctx, vague)


def test_the_last_pass_has_to_decide_every_correction(ctx):
    keep(ctx, draft())
    keep(ctx, CheckReport(summary="s", corrections=[correction("minor")], another_check=False))
    task = STAGE.task(ctx)
    assert "Decide each of these corrections: 2.1." in task
    assert "`KNOWLEDGE_BASE.md` has 3 of at most 60 numbered entries." in task
    final = FinalAnalysis(verdict="go", summary="s", story=story())
    assert failures(ctx, final) == {"decides every correction": "2.1"}
    decided = Resolution(correction="2.1", decision="rejected", reason="r")
    assert failures(ctx, final.model_copy(update={"resolutions": [decided]})) == {}


def test_the_last_pass_replaces_the_draft_in_the_document(ctx):
    gone = KnowledgeChange(action="remove", id="K-9", quote="q", why="There is no limit.")
    keep(ctx, draft(knowledge=[gone]))
    keep(ctx, CheckReport(summary="Nothing to correct.", another_check=False))
    document = (ctx.spec / STAGE.document).read_text("utf-8")
    assert "(a draft that is still being checked)" in document
    assert "- remove K-9: There is no limit.\n" in document
    better = story(rules=[rule("Done tasks come last.")])
    keep(ctx, FinalAnalysis(verdict="go", summary="s", story=better))
    document = (ctx.spec / STAGE.document).read_text("utf-8")
    assert "Done tasks come last." in document and "Open tasks come first." not in document
    assert "still being checked" not in document
    assert "| 2, check | model |" in document and "Nothing to correct." in document


@pytest.mark.parametrize(("scenario", "third"), [(None, "final"), ("questions", "check")])
def test_your_settings_limit_the_loop_of_a_real_run_only(ctx, settings, scenario, third):
    settings(ANALYST_MODEL="super", ANALYST_CHECK_MODELS="second", ANALYST_MAX_PASSES="4")
    ctx.settings, ctx.run.scenario = load_settings(), scenario
    keep(ctx, draft())
    assert STAGE.assignment(ctx).model == "second"
    keep(ctx, CheckReport(summary="s", another_check=False, corrections=[correction()]))
    assert STAGE.assignment(ctx).label == f"pass 3, {third}"


def test_each_kind_of_pass_has_its_own_form_and_shares_the_standard(ctx):
    answers = {
        "draft": draft(),
        "check": CheckReport(summary="s", another_check=False),
        "final": FinalAnalysis(verdict="go", summary="s", story=story()),
    }
    for number, (kind, answer) in enumerate(answers.items(), 1):
        job = STAGE.assignment(ctx)
        assert job.label == f"pass {number}, {kind}" and isinstance(answer, job.output_model)
        assert "# What a good analysis looks like" in job.prompt
        assert keep(ctx, answer).kind == kind
    assert isinstance(ctx.latest("analysis", AnalysisPass).analysis, FinalAnalysis)
