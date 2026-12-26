"""The order of the stages and what happens after each result and decision.

Pure functions: no files, no git, no agents. No model decides where a run goes next.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_dev.core.models import Option, Question, Run, Status, Step

STAGE_OF_STEP = {
    Step.ANALYSIS: "analysis",
    Step.STORY: "story",
    Step.TECH_DESIGN: "tech_design",
    Step.DEVELOPMENT: "development",
    Step.QA: "qa",
    Step.DELIVERY: "delivery",
}


@dataclass(frozen=True)
class Outcome:
    """What a step ended with, for example `go`, `bugs` or `gate_failed`."""

    result: str
    detail: str = ""


@dataclass
class Move:
    step: Step
    status: Status = Status.RUNNING
    question: Question | None = None
    message: str = ""
    feedback: dict[str, str] = field(default_factory=dict)
    new_round: bool = False
    extra_rounds: int = 0
    extra_calls: int = 0
    dirty_ok: bool = False
    skip_failing: bool = False
    approve_story: bool = False
    accept_bugs: bool = False
    accept: bool = False


ABANDON = Option(action="abandon", label="Abandon the run", style="danger")


def _ask(
    step: Step,
    kind: str,
    title: str,
    options: list[Option],
    message: str = "",
    **move: object,
) -> Move:
    question = Question(kind=kind, title=title, message=message, options=[*options, ABANDON])
    return Move(step, Status.WAITING, question, **move)


def calls_limit_reached(run: Run, extra_calls: int) -> Move:
    return _ask(
        run.step,
        "calls",
        f"Agent call limit reached ({run.agent_calls} of {run.call_limit})",
        [Option(action="allow_more", label=f"Allow {extra_calls} more calls", style="primary")],
    )


def after_step(run: Run, outcome: Outcome) -> Move:
    result, detail = outcome.result, outcome.detail

    if result == "not_available":
        return Move(run.step, Status.STOPPED, message=detail)
    if result == "gate_failed":
        retry = Option(action="retry", label="Try again", text="optional", style="primary")
        title = "The result did not pass the gate"
        if run.step == Step.START:
            title = "The repository is not ready"
        return _ask(run.step, "gate", title, [retry], detail)

    match run.step, result:
        case Step.START, "passed":
            return Move(Step.ANALYSIS)
        case Step.START, "dirty":
            return _ask(
                Step.START,
                "dirty",
                "Your repository has uncommitted changes",
                [
                    Option(action="continue", label="Continue without them", style="primary"),
                    Option(action="retry", label="I committed them, check again"),
                ],
                detail,
            )
        case Step.START, "baseline_red":
            return _ask(
                Step.START,
                "baseline",
                "The project is not green before any change",
                [
                    Option(action="retry", label="I fixed it, check again", style="primary"),
                    Option(action="skip_checks", label="Continue and skip the failing checks"),
                ],
                detail,
            )
        case Step.ANALYSIS, "go":
            return Move(Step.STORY)
        case Step.ANALYSIS, "needs_input":
            return _ask(
                Step.ANALYSIS,
                "analysis",
                "The Analyst has objections",
                [
                    Option(
                        action="answer",
                        label="Answer and analyse again",
                        text="required",
                        style="primary",
                    ),
                    Option(action="override", label="Continue anyway"),
                ],
                detail,
            )
        case Step.STORY, "done":
            version = run.iterations.get("story", 1)
            return _ask(
                Step.APPROVAL,
                "approval",
                f"Approve story version {version}?",
                [
                    Option(action="approve", label=f"Approve version {version}", style="primary"),
                    Option(action="changes", label="Send back with comments", text="required"),
                ],
            )
        case Step.TECH_DESIGN, "ready":
            return Move(Step.DEVELOPMENT)
        case Step.TECH_DESIGN, "story_needs_change":
            return _ask(
                Step.TECH_DESIGN,
                "design_change",
                "The Architect says the story needs a change",
                [
                    Option(
                        action="back_to_po",
                        label="Send back to the Product Owner",
                        text="optional",
                        style="primary",
                    ),
                    Option(action="continue", label="Build it anyway"),
                ],
                detail,
            )
        case Step.DEVELOPMENT, "done":
            return Move(Step.QA)
        case ((Step.DEVELOPMENT | Step.QA), "blocked"):
            who = "The Developer" if run.step == Step.DEVELOPMENT else "QA"
            answer = Option(action="answer", label="Answer", text="required", style="primary")
            return _ask(run.step, "blocked", f"{who} has a question", [answer], detail)
        case Step.QA, "ok":
            return Move(Step.DELIVERY)
        case Step.QA, "bugs":
            bugs = {"development": detail}
            if run.round < run.round_limit:
                return Move(Step.DEVELOPMENT, new_round=True, feedback=bugs)
            return _ask(
                Step.QA,
                "rounds",
                f"QA still finds bugs after {run.round} round{'s' if run.round > 1 else ''}",
                [
                    Option(action="more_rounds", label="Allow more rounds", style="primary"),
                    Option(action="accept_anyway", label="Deliver with open bugs"),
                ],
                detail,
                feedback=bugs,
            )
        case Step.DELIVERY, "done":
            return _ask(
                Step.ACCEPTANCE,
                "acceptance",
                "Accept the result?",
                [
                    Option(action="accept", label="Accept and create the branch", style="primary"),
                    Option(action="send_back", label="Send back with comments", text="required"),
                ],
                "QA still finds bugs: see the open points in 06-delivery.md."
                if run.bugs_accepted
                else "",
            )
        case Step.DELIVERY, "checks_failed":
            send_back = Option(
                action="send_back",
                label="Send back to the Developer",
                text="optional",
                style="primary",
            )
            return _ask(
                Step.DELIVERY,
                "final_checks",
                "The final checks did not pass",
                [send_back],
                detail,
                feedback={"development": detail},
            )
        case Step.DONE, "delivered":
            return Move(
                Step.DONE, Status.DONE, message=f"Branch {detail} is now in your repository."
            )
    raise ValueError(f"No transition from step {run.step} with result {result!r}")


def after_decision(run: Run, action: str, text: str, max_rounds: int, max_calls: int) -> Move:
    if action == "abandon":
        return Move(run.step, Status.ABANDONED, message="Abandoned by you.")

    stage = STAGE_OF_STEP.get(run.step, "")
    note = f"\nNote from the user: {text}" if text else ""

    match run.question.kind if run.question else None, action:
        case "dirty", "continue":
            return Move(Step.START, dirty_ok=True)
        case (("dirty" | "baseline"), "retry"):
            return Move(Step.START)
        case "baseline", "skip_checks":
            return Move(Step.START, skip_failing=True)
        case "analysis", "answer":
            return Move(Step.ANALYSIS, feedback={"analysis": text})
        case "analysis", "override":
            return Move(Step.STORY)
        case "approval", "approve":
            return Move(Step.TECH_DESIGN, approve_story=True)
        case "approval", "changes":
            return Move(Step.STORY, feedback={"story": text})
        case "design_change", "back_to_po":
            reason = f"The Architect asks for a change: {run.question.message}{note}"
            return Move(Step.STORY, feedback={"story": reason})
        case "design_change", "continue":
            return Move(Step.DEVELOPMENT)
        case "blocked", "answer":
            return Move(run.step, feedback={stage: f"Answer to your question: {text}"})
        case "rounds", "more_rounds":
            return Move(Step.DEVELOPMENT, new_round=True, extra_rounds=max_rounds)
        case "rounds", "accept_anyway":
            return Move(Step.DELIVERY, accept_bugs=True)
        case "gate", "retry":
            previous = f"The gate rejected your previous attempt:\n{run.question.message}{note}"
            return Move(run.step, feedback={stage: previous} if stage else {})
        case "final_checks", "send_back":
            problem = f"The final checks failed:\n{run.question.message}{note}"
            return Move(Step.DEVELOPMENT, new_round=True, feedback={"development": problem})
        case "calls", "allow_more":
            return Move(run.step, extra_calls=max_calls)
        case "acceptance", "accept":
            return Move(Step.DONE, accept=True)
        case "acceptance", "send_back":
            sent_back = f"The user sent the result back: {text}"
            return Move(Step.DEVELOPMENT, new_round=True, feedback={"development": sent_back})
    raise ValueError(f"Action {action!r} does not answer this question")
