"""One turn of a stage: gate, second tries, challenges, reviewer and what it costs.

The Product Owner's turn stands for all of them.
"""

from dataclasses import replace

import pytest

from agent_dev.agents.runner import AgentResult
from agent_dev.core.errors import SessionLost
from agent_dev.core.models import ChallengeAnswer, Challenges, Finding, Review, Step
from agent_dev.stages.story.contract import Story


@pytest.fixture
def drive(at_story):
    return at_story


def altered(drive, **changes):
    """The prepared answer with something else in it."""

    def answer(request):
        result = drive.script.simulated.run(request)
        output = result.output.model_copy(update=changes, deep=True)
        return replace(result, output=output)

    return answer


def answers(*decisions, **more):
    return {
        "answers": [
            ChallengeAnswer(id=f"CH-{number}", decision=decision, text="t", **more)
            for number, decision in enumerate(decisions, 1)
        ]
    }


def test_a_rejected_result_goes_back_to_its_author_in_the_same_session(drive):
    drive.script.instead["product_owner"] = [altered(drive, out_of_scope=[])]
    run = drive.advance()
    assert run.step == Step.APPROVAL
    first, second = drive.script.asked("product_owner")
    assert first.resume is None and second.resume == "simulated-product_owner-1"
    assert "says what is out of scope" in second.task
    assert "# Feature" in first.task and "# Feature" not in second.task  # it knows its task


def test_you_are_asked_when_the_tries_are_used_up_and_the_turn_starts_again(drive, settings):
    settings(MAX_GATE_FIXES="1")
    drive.script.instead["product_owner"] = [altered(drive, out_of_scope=[])] * 2
    run = drive.advance()
    assert (run.question.kind, run.step) == ("gate", Step.STORY)
    assert drive.decide("retry", "Leave out the search").step == Step.APPROVAL
    again = drive.script.asked("product_owner")[-1]
    assert again.resume is None and "Leave out the search" in again.task


def test_a_lost_session_starts_afresh_with_the_whole_task(drive):
    drive.script.instead["product_owner"] = [altered(drive, out_of_scope=[]), SessionLost("gone")]
    assert drive.advance().step == Step.APPROVAL
    last = drive.script.asked("product_owner")[-1]
    assert last.resume is None
    assert "# Feature" in last.task and "says what is out of scope" in last.task


@pytest.mark.parametrize(
    ("reply", "failure"),
    [
        (answers("accepted"), "CH-2: no answer"),
        ({**answers("accepted", "accepted"), "result": None}, "accepted challenges changed"),
        (
            answers("accepted", "rejected", file="app.py", quote="not in there"),
            "rejected challenges are answered with a quote",
        ),
    ],
)
def test_an_author_cannot_dodge_a_challenge(drive, reply, failure):
    drive.script.instead["answer_story"] = [altered(drive, **reply)]
    assert drive.advance().step == Step.APPROVAL
    second = drive.script.asked("answer_story")[1]
    assert failure in second.task and "answer every challenge again" in second.task
    assert drive.script.calls.count("challenge_story") == 1


def test_an_answer_can_change_the_result_or_leave_it(drive):
    drive.advance()
    story = drive.output("story-1", Story)
    assert story.edge_cases[-1].case.startswith("The user adds a task")
    kept = drive.output("challenge-story-1", Challenges)
    assert kept.changed and [number for number, *_ in kept.rejected] == ["CH-2"]
    message = drive.run.question.message
    assert "disagree" in message and "CH-2 (minor)" in message and "CH-1" not in message


def test_a_turn_that_starts_again_is_challenged_again(drive, settings):
    settings(MAX_GATE_FIXES="0")
    drive.script.instead["answer_story"] = [altered(drive, **answers("accepted"))]
    assert drive.advance().question.kind == "gate"
    assert drive.decide("retry").step == Step.APPROVAL
    assert drive.script.calls.count("challenge_story") == 2


def test_a_blocking_reviewer_sends_the_result_back_once_it_holds(drive, settings):
    settings(STORY_REVIEWER_MODE="blocking")
    finding = Finding(severity="high", file="app.py", quote="TaskStore", comment="Not testable")
    drive.script.instead["story_reviewer"] = [
        lambda request: AgentResult(Review(findings=[finding]))
    ]
    assert drive.advance().step == Step.APPROVAL
    assert "Not testable" in drive.script.asked("product_owner")[-1].task
    assert drive.script.calls.count("story_reviewer") == 2


def test_the_price_of_a_resumed_session_is_counted_once(drive):
    def costing(price, **changes):
        def answer(request):
            result = altered(drive, **changes)(request)
            return replace(result, session_id="s", cost_usd=price, model="another")

        return answer

    # a session reports what it cost from its start
    drive.script.instead["product_owner"] = [costing(0.5, out_of_scope=[]), costing(0.8)]
    drive.script.instead["answer_story"] = [costing(0.9)]
    run = drive.advance()
    spent = [call for call in run.usage if call.role == "Product Owner"]
    # the last one keeps the project files, in a session of its own
    assert [round(call.cost_usd, 2) for call in spent] == [0.5, 0.3, 0.1, 0.0]
    assert [call.answered_by for call in spent] == ["another", "another", "another", ""]
