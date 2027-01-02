"""Whole runs on simulated agents."""

from datetime import datetime

import pytest

from agent_dev.agents.runner import AgentResult
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached
from agent_dev.core.models import Challenge, ChallengeAnswer, Challenges, Status, Step
from agent_dev.stages.analysis.contract import Draft
from agent_dev.stages.challenges import ChallengeList
from agent_dev.target.workspace import git

LIMIT = PlanLimitReached(datetime(2026, 12, 27, 12, 0).astimezone())
HAPPY = [
    *["analyst"] * 3,
    *["product_owner", "challenge_story", "answer_story", "story_reviewer", "files_story"],
    *["architect", "challenge_tech_design", "answer_tech_design", "design_reviewer"],
    "files_tech_design",
    *["plan_development", "developer", "challenge_development", "answer_development"],
    "knowledge_development",
    *["qa", "challenge_qa"],
    "code_reviewer",
]


def on_branch(run, path):
    return git(run.repo, "show", f"{run.delivered_branch}:{path}").stdout


def test_a_run_ends_with_a_branch_that_holds_the_knowledge_base(start):
    drive = start("happy")
    assert drive.advance().step == Step.APPROVAL
    assert drive.decide("approve").step == Step.ACCEPTANCE
    run = drive.decide("accept")
    assert run.status == Status.DONE
    assert drive.script.calls == HAPPY

    knowledge = on_branch(run, "KNOWLEDGE_BASE.md")
    for line in ("**K-2** A task is open", "## Pitfalls", "Source: user", "Source: `app.py`"):
        assert line in knowledge
    analysis = on_branch(run, f"{run.spec_dir}/01-analysis.md")
    assert "**2.1** (minor)" in analysis and "**Applied** in the last pass" in analysis
    delivery = on_branch(run, f"{run.spec_dir}/06-delivery.md")
    assert "Challenge that the author rejected: development" in delivery
    # a protection with a passing test is a rule of the system from now on
    architecture = on_branch(run, "ARCHITECTURE.md")
    assert "normalize_status() turns every status" in architecture
    assert '"test_sec_1_a_status_from_the_address_never_reaches_the_page"' in architecture
    assert "Security (medium)" in on_branch(run, "PRODUCT.md")
    assert "**C-1** The tasks and their rules live" in on_branch(run, "CODE_STANDARDS.md")


def test_the_architect_sends_the_story_back_and_leaves_a_risk_to_you(start):
    drive = start("design")
    drive.advance()
    run = drive.decide("approve")
    assert (run.question.kind, run.step) == ("design_change", Step.TECH_DESIGN)
    assert "AC-5" in run.question.message
    run = drive.decide("back_to_po")
    assert (run.question.kind, run.step) == ("approval", Step.APPROVAL)
    run = drive.decide("approve")
    assert (run.question.kind, run.step) == ("design_risk", Step.TECH_DESIGN)
    assert "Open risk: Anyone who reaches the page" in run.question.message
    run = drive.decide("rework", "Keep it small, but say what it costs.")
    assert run.step == Step.ACCEPTANCE
    document = drive.document("03-tech-design.md")
    assert "Revised after your comment: The design was sent back: Keep it small" in document


def test_only_the_first_pass_asks_and_the_answers_are_worked_in(start):
    drive = start("questions")
    run = drive.advance()
    assert run.question.kind == "questions"
    assert [field.id for field in run.question.fields] == ["Q-1", "Q-2"]
    assert all(field.default in field.options for field in run.question.fields)

    run = drive.decide("answer", "It is only for me.", Q_2="Yes, but not overnight")
    assert run.step == Step.APPROVAL
    assert [d.kind for d in run.decisions] == ["questions"]
    assert run.decisions[0].answers == {
        "Q-1": "Yes, start with all tasks",  # left open, so the recommended one counts
        "Q-2": "Yes, but not overnight",
    }
    document = drive.document("01-analysis.md")
    for line in ("**Answer:** Yes, but not overnight", "**Comment of the user:** It is only for"):
        assert line in document
    assert "gone from the list" in document
    assert "**Confirmed** by a later check" in document


@pytest.mark.parametrize(
    ("values", "third"),
    [
        ({"ANALYST_CHECK_MODELS": "super,second,third,fourth"}, "third"),
        # the prepared answers need two checks, also when your settings do not allow for them
        ({"ANALYST_CHECK_MODELS": "second", "ANALYST_MAX_PASSES": "3"}, "claude-sonnet-5-6"),
    ],
)
def test_every_check_runs_on_a_model_of_its_own_and_the_strongest_one_begins_and_ends(
    start, settings, values, third
):
    settings(ANALYST_MODEL="super", **values)
    drive = start("questions")
    drive.advance()
    assert drive.decide("answer").step == Step.APPROVAL
    assert [r.model for r in drive.script.asked("analyst")] == ["super", "second", third, "super"]


def test_knowledge_that_the_user_did_not_confirm_is_left_out(start):
    drive = start("questions")
    drive.advance()
    drive.decide("answer", Q_1="No, start with the open tasks only")
    assert "the user did not say what it quotes" in drive.document("01-analysis.md")
    knowledge = (drive.store.clone_dir(drive.id) / "KNOWLEDGE_BASE.md").read_text("utf-8")
    assert "K-3" in knowledge and "opens with all tasks" not in knowledge


def test_an_idea_that_was_advised_against_can_be_explained(start):
    drive = start("objection")
    run = drive.advance()
    assert (run.question.kind, run.step) == ("analysis", Step.ANALYSIS)
    assert "Tasks are lost with every restart" in run.question.message
    run = drive.decide("answer", "I never restart it.")
    assert run.step == Step.APPROVAL
    assert "I never restart it." in drive.script.asked("analyst")[3].task
    assert "**Verdict: go**" in drive.document("01-analysis.md")


def test_an_idea_that_is_built_anyway_gets_its_story_first(start):
    drive = start("objection")
    drive.advance()
    run = drive.decide("override")
    assert run.step == Step.APPROVAL
    assert "That is settled: describe the story" in drive.script.asked("analyst")[3].task
    document = drive.document("01-analysis.md")
    assert "**Verdict: go**" in document and "Build it anyway" in document


def test_a_bug_leads_to_another_round_without_new_challenges(start):
    drive = start("bugs")
    drive.advance()
    run = drive.decide("approve")
    assert (run.step, run.round) == (Step.ACCEPTANCE, 2)
    assert drive.script.calls.count("challenge_development") == 1
    assert drive.script.calls.count("challenge_qa") == 1  # not for the turn that found bugs


def test_an_author_can_prove_its_point_with_its_own_document(at_story):
    drive, spec = at_story, at_story.run.spec_dir

    def doubt(**passage):
        challenge = Challenge(
            severity="minor", challenge="Why?", consequence="It breaks.", **passage
        )
        return lambda request: AgentResult(ChallengeList(summary="s", challenges=[challenge]))

    def proof(**passage):
        answer = ChallengeAnswer(id="CH-1", decision="rejected", text="Because.", **passage)
        return lambda request: AgentResult(request.output_model(answers=[answer]))

    for stage, title in (("development", "Development"), ("qa", "QA")):
        number = {"development": "04", "qa": "05"}[stage]
        passage = {"file": f"{spec}/{number}-{stage}.md", "quote": f"# {title}: Filter tasks"}
        drive.script.instead[f"challenge_{stage}"] = [doubt(**passage)]
        drive.script.instead[f"answer_{stage}"] = [proof(**passage)]
    drive.advance()
    assert drive.decide("approve").step == Step.ACCEPTANCE
    assert drive.script.calls.count("answer_development") == 1  # the gate took it at once
    assert drive.script.calls.count("answer_qa") == 1


@pytest.mark.parametrize(
    ("call", "problem"),
    [
        ("answer_story", LIMIT),
        ("challenge_tech_design", LIMIT),
        ("knowledge_development", EnvironmentFailure("no network")),
    ],
)
def test_a_pause_never_repeats_a_finished_call(at_story, call, problem):
    drive, left = at_story, HAPPY[3:]
    drive.script.instead[call] = [problem]
    run = drive.advance()
    if run.status == Status.WAITING:
        run = drive.decide("approve")
    assert run.status == (Status.PAUSED if problem is LIMIT else Status.FAILED)
    run = drive.advance()
    at = left.index(call)
    expected = [*left[: at + 1], *left[at:]]  # only that call is there twice
    assert drive.script.calls == expected[: len(drive.script.calls)]
    assert run.status == Status.WAITING and run.step in (Step.APPROVAL, Step.ACCEPTANCE)
    assert run.agent_calls == 3 + len(drive.script.calls) - 1
    assert drive.output("challenge-story-1", Challenges).answers


def test_without_challenges_nothing_is_asked(at_story, settings):
    settings(ANALYST_CHALLENGE_MODE="off", DESIGN_ATTACKER_MODE="off")
    at_story.advance()
    assert at_story.decide("approve").step == Step.ACCEPTANCE
    without = [call for call in HAPPY[3:] if not call.startswith(("challenge", "answer"))]
    assert at_story.script.calls == without


def test_the_design_attacker_has_a_switch_of_its_own(at_story, settings):
    settings(ANALYST_CHALLENGE_MODE="off")
    at_story.advance()
    assert at_story.decide("approve").step == Step.ACCEPTANCE
    asked = [call for call in at_story.script.calls if call.startswith("challenge")]
    assert asked == ["challenge_tech_design"]


def test_real_agents_hand_over_what_is_ready(start):
    """Everything up to the Developer is connected to Claude, QA is not."""
    drive = start(None)
    assert drive.advance().step == Step.APPROVAL
    run = drive.decide("approve")
    assert (run.question.kind, run.step) == ("handover", Step.QA)
    run = drive.decide("accept")
    assert run.status == Status.DONE
    assert drive.script.calls == HAPPY[: HAPPY.index("qa")]
    assert "?status=" in on_branch(run, "app.py")
    assert "SEC-1" in on_branch(run, f"{run.spec_dir}/03-tech-design.md")
    assert "## Trust boundaries" in on_branch(run, "ARCHITECTURE.md")
    assert "**K-3**" in on_branch(run, "KNOWLEDGE_BASE.md")
    assert "**Verdict: go**" in on_branch(run, f"{run.spec_dir}/01-analysis.md")
    assert "Approved by you on" in on_branch(run, f"{run.spec_dir}/02-story.md")
    assert "data-testid" in on_branch(run, f"{run.spec_dir}/mockups/filter-bar.html")


# --- full auto ---


def test_full_auto_leads_from_the_description_to_the_branch(start):
    drive = start("questions", full_auto=True)
    run = drive.advance()
    assert run.status == Status.DONE
    assert [d.kind for d in run.decisions] == ["questions", "approval", "acceptance"]
    assert all(d.auto for d in run.decisions)
    assert "Approved by full auto on" in on_branch(run, f"{run.spec_dir}/02-story.md")
    delivery = on_branch(run, f"{run.spec_dir}/06-delivery.md")
    for line in ("Accepted by full auto on", "Take the recommended answers (full auto)"):
        assert line in delivery

    # what nobody said must not pass for your words: not for the later passes, not for later runs
    draft, *later = drive.script.asked("analyst")
    assert "the user was not asked" not in draft.task
    assert all("the user was not asked" in request.task for request in later)
    analysis = on_branch(run, f"{run.spec_dir}/01-analysis.md")
    assert "**Taken without asking (full auto):** Yes, start with all tasks" in analysis
    assert "the user did not say what it quotes" in analysis
    assert "opens with all tasks" not in on_branch(run, "KNOWLEDGE_BASE.md")


def test_full_auto_builds_what_was_asked_although_the_analyst_objects(start):
    drive = start("objection", full_auto=True)
    run = drive.advance()
    assert run.status == Status.DONE
    assert [d.action for d in run.decisions] == ["override", "approve", "accept"]
    again = drive.script.asked("analyst")[3].task
    assert "do not look for something else to build" in again
    assert "The user sent your previous analysis back" not in again
    # the later passes and you read what was done, not the instruction as if it came from you
    analysis = on_branch(run, f"{run.spec_dir}/01-analysis.md")
    assert "Build it anyway, unless it is there already (full auto)\n" in analysis
    assert "do not look for something else" not in analysis


def test_full_auto_works_around_an_untidy_repository(start, repo):
    profile = repo / ".agent-dev.toml"
    red = profile.read_text("utf-8").replace("-c pass", '-c "exit(1)"')
    profile.write_text(red, encoding="utf-8")
    git(repo, "commit", "--quiet", "--all", "-m", "The tests fail")
    (repo / "app.py").write_text("half finished", encoding="utf-8")
    run = start(None, full_auto=True).advance()
    assert run.status == Status.DONE
    assert [d.action for d in run.decisions] == ["continue", "skip_checks", "approve", "accept"]
    assert run.skipped_checks == ["test"]
    assert "half finished" not in on_branch(run, "app.py")
    assert (repo / "app.py").read_text("utf-8") == "half finished"


def test_full_auto_gives_up_at_some_point_and_goes_on_after_your_answer(start):
    drive = start(None, full_auto=True)
    without_a_reason = Draft(verdict="reject", summary="s")
    drive.script.instead["analyst"] = [lambda request: AgentResult(without_a_reason)] * 9
    run = drive.advance()
    assert (run.status, run.question.kind) == (Status.WAITING, "gate")
    assert len(drive.script.calls) == 9  # three turns with three attempts each
    run = drive.decide("retry")
    assert run.status == Status.DONE
    assert [d.auto for d in run.decisions] == [True, True, False, True, True]
