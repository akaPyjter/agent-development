"""The order of the stages and what happens after each result and decision.

Pure functions: no files, no git, no agents. No model decides where a run goes next.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_dev.core.models import AnswerField, Option, Question, Run, Status, Step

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
    fields: tuple[AnswerField, ...] = ()  # what you are asked, one answer each
    two_looks: bool = False  # the story has two sets of mockups to choose from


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
    look: str = ""  # of the mockups you chose when you approved
    accept_bugs: bool = False
    accept: bool = False


ABANDON = Option(action="abandon", label="Abandon the run", style="danger")
BUILD_ANYWAY = (
    "The user knows your objections and wants it built all the same. That is settled: describe the "
    "story, with the verdict `go`. An objection that remains is `minor` and says that the user "
    "accepts it."
)
_ALL_OF_IT = (
    "Design the whole story, with the verdict `ready`. Where a criterion cannot be met as written, "
    "design the closest behaviour that can be built, and name what is missing as a `high` risk."
)
DESIGN_IT_ANYWAY = (
    f"The user knows what stands in the way and wants it built all the same. That is settled. "
    f"{_ALL_OF_IT}"
)
DESIGN_OUT_THE_RISKS = (
    "The run is on full auto, so nobody can weigh these risks. Change the design so that no "
    "serious risk stays open, within the story. What cannot be avoided stays listed, with what "
    "it would take to avoid it."
)


@dataclass(frozen=True)
class Reply:
    """What full auto answers in your place."""

    action: str
    label: str = ""  # for the documents, when the option does not say it
    tell: str = ""  # what the agent is told: an instruction of this program, not a word of yours
    times: int | None = None  # in one run. None: as often as the question comes up


BUILD_WHAT_IS_MISSING = (
    "The run is on full auto, so nobody can weigh your objections. The user asked for this and "
    "wants it built. Describe the story that does what was asked, in its smallest useful form, "
    "with the verdict `go`. An objection that remains is `minor`. Stay with `reject` only when the "
    "application does all of it already, and do not look for something else to build then."
)
DECIDE_YOURSELF = (
    "The run is on full auto, so nobody can answer. Decide it yourself: take the simplest way that "
    "fits the story and the design, and say in your report what you chose and why."
)

# For every kind of question, the first reply that it offers and that is not used up. Replies that
# lead back are counted: a run must not go round in circles at your expense. When none is left, the
# question is yours.
FULL_AUTO: dict[str, tuple[Reply, ...]] = {
    "dirty": (Reply("continue"),),
    "profile": (Reply("use", "Take the proposed commands", times=1),),
    "baseline": (Reply("skip_checks"),),
    "questions": (Reply("answer", "Take the recommended answers"),),
    "analysis": (
        Reply("first_part"),
        Reply(
            "override",
            "Build it anyway, unless it is there already",
            BUILD_WHAT_IS_MISSING,
            times=1,
        ),
    ),
    "approval": (Reply("approve"),),
    "design_change": (
        Reply("back_to_po", times=1),
        Reply(
            "continue",
            tell="The run is on full auto, so nobody can weigh your objections. The user asked for "
            f"this feature. {_ALL_OF_IT}",
        ),
    ),
    "design": (Reply("build"),),
    "design_risk": (
        Reply("rework", "Have the risks designed out", DESIGN_OUT_THE_RISKS, times=1),
        Reply("build"),
    ),
    "blocked": (Reply("answer", "Let the role decide", DECIDE_YOURSELF, times=2),),
    "gate": (Reply("retry", times=2),),
    "rounds": (Reply("accept_anyway"),),
    "final_checks": (Reply("send_back", times=2),),
    "calls": (Reply("allow_more", times=1),),
    "acceptance": (Reply("accept"),),
    "handover": (Reply("accept"),),
}


def automatic_reply(run: Run) -> Reply | None:
    """What a run on full auto answers by itself. None: it waits for you."""
    question = run.question
    if question is None or not run.full_auto:
        return None
    if run.step == Step.START and question.kind == "gate":
        return None  # only you can repair your repository
    offered = {option.action for option in question.options}
    given = [(d.kind, d.action) for d in run.decisions if d.auto]
    for reply in FULL_AUTO.get(question.kind, ()):
        left = reply.times is None or given.count((question.kind, reply.action)) < reply.times
        if left and reply.action in offered:
            return reply
    return None


def _ask(
    step: Step,
    kind: str,
    title: str,
    options: list[Option],
    message: str = "",
    fields: tuple[AnswerField, ...] = (),
    **move: object,
) -> Move:
    question = Question(
        kind=kind,
        title=title,
        message=message,
        options=[*options, ABANDON],
        fields=list(fields),
    )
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
    open_bugs = ""
    if run.bugs_accepted:
        open_bugs = "QA still finds bugs: see the open points in 06-delivery.md."

    if result == "not_available":
        if not any(run.iterations.get(stage) for stage in STAGE_OF_STEP.values()):
            return Move(run.step, Status.STOPPED, message=detail)
        branch = Option(
            action="accept", label="Create a branch with what is ready", style="primary"
        )
        return _ask(run.step, "handover", "Real agents go no further yet", [branch], detail)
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
        case Step.START, "no_profile":
            return _ask(
                Step.START,
                "profile",
                "How is this project set up and checked?",
                [
                    Option(action="use", label="Use these commands", style="primary"),
                    Option(action="skip", label="Continue without them"),
                ],
                detail,
                outcome.fields,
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
        case Step.ANALYSIS, "next_pass":
            return Move(Step.ANALYSIS)
        case Step.ANALYSIS, "questions":
            count = len(outcome.fields)
            return _ask(
                Step.ANALYSIS,
                "questions",
                f"The Analyst has {count} question{'s' if count > 1 else ''}",
                [
                    Option(
                        action="answer",
                        label="Send the answers",
                        text="optional",
                        style="primary",
                    )
                ],
                detail,
                outcome.fields,
            )
        case Step.ANALYSIS, "reject":
            return _ask(
                Step.ANALYSIS,
                "analysis",
                "The Analyst advises against building this",
                [
                    Option(
                        action="answer",
                        label="Explain and analyse again",
                        text="required",
                        style="primary",
                    ),
                    Option(action="override", label="Build it anyway"),
                ],
                detail,
            )
        case Step.ANALYSIS, "too_big":
            return _ask(
                Step.ANALYSIS,
                "analysis",
                "The Analyst sees more than one story",
                [
                    Option(action="first_part", label="Build the first part now", style="primary"),
                    Option(
                        action="answer",
                        label="Change the request and analyse again",
                        text="required",
                    ),
                ],
                detail,
            )
        case Step.STORY, "done":
            version = run.iterations.get("story", 1)
            approve = Option(action="approve", label=f"Approve version {version}", style="primary")
            choices = [approve]
            if outcome.two_looks:
                approve.label += ", current look"
                refreshed = f"Approve version {version}, refreshed look"
                choices.append(Option(action="approve_refreshed", label=refreshed))
            changes = Option(action="changes", label="Send back with comments", text="required")
            return _ask(
                Step.APPROVAL,
                "approval",
                f"Approve story version {version}?",
                [*choices, changes],
                detail,
            )
        case Step.TECH_DESIGN, "ready":
            return Move(Step.DEVELOPMENT)
        case Step.TECH_DESIGN, ("decide" | "risky"):
            kind, title = "design", "The design takes decisions that are yours"
            if result == "risky":
                kind, title = "design_risk", "The design leaves a serious risk open"
            return _ask(
                Step.TECH_DESIGN,
                kind,
                title,
                [
                    Option(action="build", label="Build it like this", style="primary"),
                    Option(action="rework", label="Send back to the Architect", text="required"),
                ],
                detail,
            )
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
                open_bugs,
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
            message = f"Branch {detail} is now in your repository. {open_bugs}".strip()
            return Move(Step.DONE, Status.DONE, message=message)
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
        case "profile", ("use" | "skip"):
            return Move(Step.START)  # the start checks read your answer
        case "baseline", "skip_checks":
            return Move(Step.START, skip_failing=True)
        case "questions", "answer":
            return Move(Step.ANALYSIS)  # the next pass reads the answers in the document
        case "analysis", "answer":
            return Move(Step.ANALYSIS, feedback={"analysis": text})
        case "analysis", "override":
            return Move(Step.ANALYSIS, feedback={"analysis": text or BUILD_ANYWAY})
        case "analysis", "first_part":
            return Move(Step.STORY)
        case "approval", ("approve" | "approve_refreshed"):
            look = ""
            if any(option.action == "approve_refreshed" for option in run.question.options):
                look = "refreshed" if action == "approve_refreshed" else "current"
            return Move(Step.TECH_DESIGN, approve_story=True, look=look)
        case "approval", "changes":
            return Move(Step.STORY, feedback={"story": text})
        case "design_change", "back_to_po":
            reason = f"The Architect asks for a change: {run.question.message}{note}"
            return Move(Step.STORY, feedback={"story": reason})
        case "design_change", "continue":
            told = text or DESIGN_IT_ANYWAY
            return Move(Step.TECH_DESIGN, feedback={"tech_design": told})
        case (("design" | "design_risk"), "build"):
            return Move(Step.DEVELOPMENT)
        case (("design" | "design_risk"), "rework"):
            about = f"The design that was sent back was asked about this:\n{run.question.message}"
            sent_back = f"The design was sent back: {text}\n\n{about}"
            return Move(Step.TECH_DESIGN, feedback={"tech_design": sent_back})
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
        case (("acceptance" | "handover"), "accept"):
            return Move(Step.DONE, accept=True)
        case "acceptance", "send_back":
            sent_back = f"The user sent the result back: {text}"
            return Move(Step.DEVELOPMENT, new_round=True, feedback={"development": sent_back})
    raise ValueError(f"Action {action!r} does not answer this question")
