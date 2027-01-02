import pytest

from agent_dev.core.models import Challenge, ChallengeAnswer, Challenges, GateResult
from agent_dev.stages import STAGES
from agent_dev.stages.challenges import (
    ChallengeList,
    check_answers,
    disagreements,
    note_for_author,
    numbered,
    prompt,
    reply_model,
)
from agent_dev.stages.story.contract import Story


@pytest.fixture
def root(tmp_path):
    (tmp_path / "02-story.md").write_text("Three filter links above the list", encoding="utf-8")
    return tmp_path


def challenge(quote="Three filter links", severity="major"):
    return Challenge(
        severity=severity,
        file="02-story.md",
        quote=quote,
        challenge="What happens to a new task?",
        consequence="It seems lost.",
    )


def answer(number, decision, **more):
    return ChallengeAnswer(id=f"CH-{number}", decision=decision, text="Because.", **more)


def failures(root, round_):
    gate = GateResult(gate="B2", stage="story")
    check_answers(root, gate, round_)
    return [check.name for check in gate.failures]


def test_a_challenge_without_a_real_quote_is_dropped_before_it_gets_a_number(root):
    asked = numbered(
        root, ChallengeList(summary="s", challenges=[challenge("made up"), challenge()])
    )
    assert list(asked.asked) == ["CH-1"] and asked.asked["CH-1"].quote == "Three filter links"
    assert asked.dropped == ["02-story.md: made up"]


def test_the_author_sees_the_doubt_the_quote_and_what_is_at_stake(root):
    note = note_for_author(numbered(root, ChallengeList(summary="s", challenges=[challenge()])))
    for part in ("**CH-1** (major)", '"Three filter links"', "What happens", "It seems lost."):
        assert part in note


def test_good_answers_pass(root):
    asked = {"CH-1": challenge(), "CH-2": challenge()}
    proof = {"file": "02-story.md", "quote": "above the list"}
    given = [answer(1, "accepted"), answer(2, "rejected", **proof)]
    done = Challenges(asked=asked, answers=given, changed=True)
    assert failures(root, done) == []
    assert disagreements(done) == [
        "CH-2 (major): What happens to a new task? - The author disagrees: Because."
    ]


@pytest.mark.parametrize(
    ("given", "changed", "failure"),
    [
        ([], False, "every challenge has one answer"),
        ([answer(1, "accepted"), answer(1, "accepted")], True, "every challenge has one answer"),
        ([answer(1, "accepted"), answer(2, "accepted")], True, "every challenge has one answer"),
        ([answer(1, "accepted")], False, "accepted challenges changed the result"),
        ([answer(1, "rejected")], False, "rejected challenges are answered with a quote"),
    ],
)
def test_answers_that_do_not_settle_it_fail(root, given, changed, failure):
    round_ = Challenges(asked={"CH-1": challenge()}, answers=given, changed=changed)
    assert failure in failures(root, round_)


def test_the_reply_keeps_the_form_of_the_stage():
    reply = reply_model(Story)
    assert reply(answers=[]).result is None
    assert reply.model_fields["result"].annotation == Story | None


def test_every_stage_with_an_author_after_the_analyst_is_challenged():
    challenged = {key for key, stage in STAGES.items() if (stage.folder / "challenge.md").is_file()}
    assert challenged == {"story", "tech_design", "development", "qa"}
    for key in challenged - {"tech_design"}:
        text = prompt(STAGES[key].folder)
        assert "You are the Analyst" in text and "# This result" in text
    # the design is attacked by a role of its own, which may run on a model of another maker
    design = STAGES["tech_design"]
    assert design.challenger == "design_attacker"
    assert "You are the Design attacker" in design.challenge_prompt()
