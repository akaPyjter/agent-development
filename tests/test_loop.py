import pytest

from agent_dev.stages.analysis.contract import (
    AnalysisPass,
    CheckReport,
    Correction,
    Draft,
    FinalAnalysis,
    Ruling,
)
from agent_dev.stages.analysis.loop import (
    Limits,
    last_cycle,
    open_cycle,
    plan_next,
    standings,
    unruled,
)

LIMITS = Limits("super", ("second", "third", "fourth"), minimum=3, maximum=5)


def draft():
    return AnalysisPass(kind="draft", model="super", draft=Draft(verdict="go", summary="s"))


def final():
    done = FinalAnalysis(verdict="go", summary="s")
    return AnalysisPass(kind="final", model="super", final=done)


def check(number=2, major=0, minor=0, more=False, confirms=()):
    corrections = {}
    for severity, count in (("major", major), ("minor", minor)):
        for _ in range(count):
            corrections[f"{number}.{len(corrections) + 1}"] = Correction(
                severity=severity, file="f", quote="q", problem="p", consequence="c", proposal="x"
            )
    report = CheckReport(
        summary="s",
        another_check=more,
        focus="the empty list" if more else "",
        rulings=[Ruling(correction=i, ruling="confirmed", reason="r") for i in confirms],
    )
    return AnalysisPass(kind="check", model="other", check=report, corrections=corrections)


def kinds(passes, limits=LIMITS):
    plan = plan_next(passes, limits)
    return plan.kind, plan.model


def test_a_quiet_idea_takes_three_passes():
    assert kinds([]) == ("draft", "super")
    assert kinds([draft()]) == ("check", "second")
    assert kinds([draft(), check(minor=2)]) == ("final", "super")


def test_a_major_correction_needs_a_second_model():
    plan = plan_next([draft(), check(major=1, minor=1)], LIMITS)
    assert (plan.kind, plan.model) == ("check", "third")
    assert "2.1" in plan.why and "2.2" not in plan.why
    settled = [draft(), check(major=1), check(3, confirms=["2.1"])]
    assert kinds(settled) == ("final", "super")


def test_a_check_may_ask_for_another_one():
    plan = plan_next([draft(), check(more=True)], LIMITS)
    assert plan.kind == "check" and "the empty list" in plan.why


def test_it_ends_at_the_maximum_whatever_the_checks_say():
    passes = [draft(), check(major=1), check(3, major=1), check(4, major=1, more=True)]
    assert kinds(passes) == ("final", "super")


@pytest.mark.parametrize("maximum", [3, 4, 5])
def test_the_number_of_passes_never_exceeds_the_maximum(maximum):
    limits = Limits("super", ("a", "b", "c", "d"), 3, maximum)
    passes = [draft()]
    while (plan := plan_next(passes, limits)).kind != "final":
        passes.append(check(len(passes) + 1, major=2, more=True))
    assert len(passes) + 1 == maximum
    assert plan.model == "super"


def test_the_minimum_adds_checks_and_every_check_has_its_own_model():
    limits = Limits("super", ("a", "b", "c"), minimum=5, maximum=5)
    passes, models = [draft()], []
    while (plan := plan_next(passes, limits)).kind != "final":
        models.append(plan.model)
        passes.append(check())
    assert models == ["a", "b", "c"] and len(passes) + 1 == 5


def test_no_model_checks_twice():
    limits = Limits("super", ("only",), minimum=4, maximum=5)
    assert kinds([draft()], limits) == ("check", "only")
    assert kinds([draft(), check(major=1)], limits) == ("final", "super")


def test_an_analysis_that_was_sent_back_starts_again():
    first = [draft(), check(major=1), final()]
    assert last_cycle(first) == first and open_cycle(first) == []
    assert kinds(first) == ("draft", "super")
    second = [*first, draft()]
    assert last_cycle(second) == open_cycle(second) == second[3:]
    assert kinds(second) == ("check", "second")


def test_standings_follow_a_correction_to_its_end():
    cycle = [draft(), check(major=2), check(3, minor=1, confirms=["2.1"])]
    assert [s.id for s in standings(cycle)] == ["2.1", "2.2", "3.1"]
    assert [s.id for s in unruled(cycle)] == ["2.2"]
