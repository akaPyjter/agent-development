"""Where a run goes next: around the Analyst, and on full auto. Whole runs cover the rest."""

import pytest

from agent_dev.core.flow import (
    Outcome,
    after_decision,
    after_step,
    automatic_reply,
    calls_limit_reached,
)
from agent_dev.core.models import AnswerField, DecisionRecord, Run, Status, Step


def run(step=Step.ANALYSIS, **more):
    return Run(id=1, repo="r", feature="f", description="d", step=step, **more)


def decide(asked, action, text=""):
    state = run(asked.step)
    state.question = asked.question
    return after_decision(state, action, text, max_rounds=3, max_calls=40)


def actions(move):
    return [option.action for option in move.question.options]


@pytest.mark.parametrize(("result", "step"), [("next_pass", Step.ANALYSIS), ("go", Step.STORY)])
def test_a_pass_leads_on_without_asking_you(result, step):
    move = after_step(run(), Outcome(result))
    assert (move.step, move.status, move.question) == (step, Status.RUNNING, None)


def test_questions_are_asked_together_and_the_loop_goes_on_with_your_answers():
    fields = tuple(AnswerField(id=f"Q-{n}", text="t", options=["a", "b"]) for n in (1, 2))
    asked = after_step(run(), Outcome("questions", "Why", fields))
    assert asked.question.title == "The Analyst has 2 questions"
    assert [field.id for field in asked.question.fields] == ["Q-1", "Q-2"]
    assert actions(asked) == ["answer", "abandon"]
    assert decide(asked, "answer").step == Step.ANALYSIS


def test_an_idea_the_analyst_advises_against():
    asked = after_step(run(), Outcome("reject", "Because"))
    assert actions(asked) == ["answer", "override", "abandon"]
    explained = decide(asked, "answer", "I need it")
    assert (explained.step, explained.feedback) == (Step.ANALYSIS, {"analysis": "I need it"})
    anyway = decide(asked, "override")
    assert anyway.step == Step.ANALYSIS and "describe the story" in anyway.feedback["analysis"]


def test_an_idea_that_is_too_big():
    asked = after_step(run(), Outcome("too_big", "Two parts"))
    assert actions(asked) == ["first_part", "answer", "abandon"]
    assert decide(asked, "first_part").step == Step.STORY
    assert decide(asked, "answer", "Only the first").feedback == {"analysis": "Only the first"}


def test_a_story_with_two_looks_is_approved_in_one_of_them():
    state = run(Step.STORY, iterations={"story": 1})
    asked = after_step(state, Outcome("done", two_looks=True))
    assert actions(asked) == ["approve", "approve_refreshed", "changes", "abandon"]
    assert asked.question.options[0].label == "Approve version 1, current look"
    assert decide(asked, "approve").look == "current"
    refreshed = decide(asked, "approve_refreshed")
    assert (refreshed.look, refreshed.approve_story) == ("refreshed", True)
    one = after_step(state, Outcome("done"))
    assert actions(one) == ["approve", "changes", "abandon"]
    assert decide(one, "approve").look == ""


def test_without_a_connected_role_you_can_take_what_is_ready():
    nothing = after_step(run(iterations={"start": 1}), Outcome("not_available", "Not yet"))
    assert nothing.status == Status.STOPPED
    ready = after_step(run(Step.STORY, iterations={"analysis": 3}), Outcome("not_available", "x"))
    assert actions(ready) == ["accept", "abandon"]
    move = decide(ready, "accept")
    assert move.step == Step.DONE and move.accept


@pytest.mark.parametrize(("result", "kind"), [("decide", "design"), ("risky", "design_risk")])
def test_you_are_asked_about_a_design_and_can_send_it_back(result, kind):
    asked = after_step(run(Step.TECH_DESIGN), Outcome(result, "New library: x 1."))
    assert (asked.question.kind, actions(asked)) == (kind, ["build", "rework", "abandon"])
    assert decide(asked, "build").step == Step.DEVELOPMENT
    back = decide(asked, "rework", "Do it without one")
    assert back.step == Step.TECH_DESIGN
    assert "Do it without one" in back.feedback["tech_design"]
    assert "New library: x 1." in back.feedback["tech_design"]


def test_build_it_anyway_asks_the_architect_for_a_design_first():
    asked = after_step(run(Step.TECH_DESIGN), Outcome("story_needs_change", "AC-5"))
    move = decide(asked, "continue")
    assert move.step == Step.TECH_DESIGN
    # what stands in the way is in the design that was sent back, which the Architect reads
    assert "wants it built all the same" in move.feedback["tech_design"]


# --- full auto ---


def asked_on_full_auto(step, result):
    state = run(step, full_auto=True, iterations={"analysis": 3}, round_limit=1)
    move = calls_limit_reached(state, 40) if result == "calls" else None
    move = move or after_step(state, Outcome(result, "detail"))
    state.step, state.question = move.step, move.question
    return state


@pytest.mark.parametrize(
    ("step", "result", "action"),
    [
        (Step.START, "dirty", "continue"),
        (Step.START, "baseline_red", "skip_checks"),
        (Step.START, "gate_failed", None),  # only you can repair the repository
        (Step.ANALYSIS, "questions", "answer"),
        (Step.ANALYSIS, "reject", "override"),
        (Step.ANALYSIS, "too_big", "first_part"),
        (Step.STORY, "not_available", "accept"),
        (Step.STORY, "gate_failed", "retry"),
        (Step.STORY, "done", "approve"),
        (Step.TECH_DESIGN, "story_needs_change", "back_to_po"),
        (Step.TECH_DESIGN, "decide", "build"),
        (Step.TECH_DESIGN, "risky", "rework"),
        (Step.DEVELOPMENT, "blocked", "answer"),
        (Step.QA, "blocked", "answer"),
        (Step.QA, "bugs", "accept_anyway"),
        (Step.QA, "calls", "allow_more"),
        (Step.DELIVERY, "checks_failed", "send_back"),
        (Step.DELIVERY, "done", "accept"),
    ],
)
def test_full_auto_answers_in_your_place(step, result, action):
    state = asked_on_full_auto(step, result)
    reply = automatic_reply(state)
    assert (reply and reply.action) == action
    if reply:
        needs = next(o.text for o in state.question.options if o.action == action)
        assert reply.tell or needs != "required"
        assert after_decision(state, reply.action, reply.tell, max_rounds=3, max_calls=40)
    state.full_auto = False
    assert automatic_reply(state) is None


@pytest.mark.parametrize(
    ("step", "result", "actions"),
    [
        (Step.ANALYSIS, "reject", ["override", None]),
        (Step.STORY, "done", ["approve"] * 4),
        (Step.STORY, "gate_failed", ["retry", "retry", None]),
        (Step.TECH_DESIGN, "story_needs_change", ["back_to_po", "continue", "continue"]),
        (Step.TECH_DESIGN, "risky", ["rework", "build", "build"]),
        (Step.DEVELOPMENT, "blocked", ["answer", "answer", None]),
        (Step.QA, "calls", ["allow_more", None]),
        (Step.DELIVERY, "checks_failed", ["send_back", "send_back", None]),
    ],
)
def test_full_auto_does_not_go_round_in_circles(step, result, actions):
    state, given = asked_on_full_auto(step, result), []

    def record(action, auto):
        kind = state.question.kind
        more = {"stage": "s", "iteration": 1, "label": "l"}
        state.decisions.append(DecisionRecord(kind=kind, action=action, auto=auto, **more))

    record(actions[0], auto=False)  # your own answers do not count
    for _ in actions:
        reply = automatic_reply(state)
        given.append(reply and reply.action)
        if reply:
            record(reply.action, auto=True)
    assert given == actions
