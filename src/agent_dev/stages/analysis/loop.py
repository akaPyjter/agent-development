"""Which pass of the analysis comes next. Pure functions: no files, no settings, no agents.

    draft (strongest model) -> check (another model), up to three times -> final (strongest model)

The checks decide how long it goes on, within the limits: a major correction needs the opinion of
a second model, and a check may ask for one more look at something it could not settle.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_dev.stages.analysis.contract import AnalysisPass, Correction, Kind, Ruling


@dataclass(frozen=True)
class Limits:
    strongest: str
    checkers: tuple[str, ...]  # one model per check, in order, never the strongest
    minimum: int
    maximum: int


@dataclass(frozen=True)
class Plan:
    kind: Kind
    model: str
    why: str


def last_cycle(passes: list[AnalysisPass]) -> list[AnalysisPass]:
    """The passes of the latest analysis. You may have sent an earlier one back."""
    start = 0
    for number, one in enumerate(passes[:-1], 1):
        if one.kind == "final":
            start = number
    return passes[start:]


def open_cycle(passes: list[AnalysisPass]) -> list[AnalysisPass]:
    """The passes of an analysis that has no final pass yet."""
    cycle = last_cycle(passes)
    return [] if cycle and cycle[-1].kind == "final" else cycle


def plan_next(passes: list[AnalysisPass], limits: Limits) -> Plan:
    done = open_cycle(passes)
    if not done:
        return Plan("draft", limits.strongest, "the first look at the request")
    checks = [one for one in done if one.kind == "check"]

    def final(why: str) -> Plan:
        return Plan("final", limits.strongest, why)

    if len(done) + 1 >= limits.maximum:
        return final("the limit of passes leaves only the last one")
    if len(checks) >= len(limits.checkers):
        return final("every model for the checks has had its turn")

    def check(why: str) -> Plan:
        return Plan("check", limits.checkers[len(checks)], why)

    if not checks:
        return check("another model reads the draft")
    if major := [i for i, c in checks[-1].corrections.items() if c.severity == "major"]:
        return check(f"a second model has to confirm or refute {', '.join(major)}")
    if checks[-1].check.another_check:
        return check(f"the last check asks for it: {checks[-1].check.focus}")
    if len(done) + 1 < limits.minimum:
        return check("the minimum of passes is not reached")
    return final("the last check found nothing that needs another opinion")


@dataclass(frozen=True)
class Standing:
    """A correction and what became of it."""

    id: str
    correction: Correction
    ruling: Ruling | None  # of a later check
    decision: str = ""  # of the last pass
    reason: str = ""


def standings(cycle: list[AnalysisPass]) -> list[Standing]:
    """Every correction of an analysis, in order."""
    rulings = {r.correction: r for one in cycle if one.check for r in one.check.rulings}
    decided = {r.correction: r for one in cycle if one.final for r in one.final.resolutions}
    return [
        Standing(
            number,
            correction,
            rulings.get(number),
            decided[number].decision if number in decided else "",
            decided[number].reason if number in decided else "",
        )
        for one in cycle
        for number, correction in one.corrections.items()
    ]


def unruled(cycle: list[AnalysisPass]) -> list[Standing]:
    """Major corrections that only one model has seen so far."""
    return [s for s in standings(cycle) if s.correction.severity == "major" and not s.ruling]
