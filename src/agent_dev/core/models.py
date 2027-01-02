"""Data shared by the engine, the stages and the panel."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Status(StrEnum):
    RUNNING = "running"
    WAITING = "waiting"  # for your decision
    PAUSED = "paused"  # plan usage limit
    FAILED = "failed"  # environment problem, can be resumed
    STOPPED = "stopped"  # cannot go further
    DONE = "done"
    ABANDONED = "abandoned"


FINAL_STATUSES = (Status.STOPPED, Status.DONE, Status.ABANDONED)


class Step(StrEnum):
    START = "start"
    ANALYSIS = "analysis"
    STORY = "story"
    APPROVAL = "approval"
    TECH_DESIGN = "tech_design"
    DEVELOPMENT = "development"
    QA = "qa"
    DELIVERY = "delivery"
    ACCEPTANCE = "acceptance"
    DONE = "done"


class Option(BaseModel):
    action: str
    label: str
    text: Literal["none", "optional", "required"] = "none"  # a note sent with the decision
    style: str = ""  # primary | danger


class AnswerField(BaseModel):
    """One of several things you are asked at once. Left empty, it takes the default."""

    id: str
    text: str
    why: str = ""
    options: list[str] = []
    default: str = ""


class Question(BaseModel):
    """Something only you can decide. A decision answers exactly one question."""

    kind: str
    title: str
    message: str = ""
    options: list[Option]
    fields: list[AnswerField] = []
    id: str = ""


class Decision(BaseModel):
    question_id: str
    action: str
    text: str = ""
    answers: dict[str, str] = {}  # id of an answer field -> what you wrote or picked
    at: str = Field(default_factory=now)


class DecisionRecord(BaseModel):
    """A decision kept with the run, so the stage documents can show it."""

    stage: str
    iteration: int
    kind: str
    action: str
    label: str
    text: str = ""
    answers: dict[str, str] = {}  # complete: defaults are filled in
    auto: bool = False  # full auto decided, not you
    at: str = Field(default_factory=now)


class Check(BaseModel):
    name: str
    # open_bugs: acceptance tests fail, and you chose to deliver all the same
    status: Literal["pass", "fail", "skipped", "not_configured", "open_bugs"]
    detail: str = ""


class GateResult(BaseModel):
    gate: str
    stage: str
    iteration: int = 1
    attempt: int = 1
    checks: list[Check] = []
    notes: list[str] = []
    at: str = Field(default_factory=now)

    @property
    def passed(self) -> bool:
        return all(check.status != "fail" for check in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if check.status == "fail"]

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append(Check(name=name, status="pass" if ok else "fail", detail=detail))


class EarlierTests(BaseModel):
    """The acceptance tests that were there before the feature, as `CaseResult.test` names them."""

    tests: list[str] = []


class Finding(BaseModel):
    severity: Literal["high", "medium", "low"]
    file: str
    quote: str
    comment: str
    suggestion: str = ""


class Review(BaseModel):
    """What a reviewer returns. `dropped` is filled in by code, not by the reviewer."""

    summary: str = ""
    findings: list[Finding] = []
    dropped: list[str] = []


class Challenge(BaseModel):
    """A doubt about another role's result that its author has to answer."""

    severity: Literal["major", "minor"] = Field(
        description="major: if you are right, the wrong thing gets built or something breaks."
    )
    file: str = Field(description="Path of the file you quote, relative to the repository.")
    quote: str = Field(description="The exact passage you doubt, copied from that file.")
    challenge: str = Field(
        description="The doubt as one direct question or statement that the author can answer."
    )
    consequence: str = Field(description="What goes wrong, and for whom, if the author is wrong.")
    suggestion: str = Field("", description="A better way, if you have one.")


class ChallengeAnswer(BaseModel):
    id: str = Field(description="The number of the challenge, for example CH-1.")
    decision: Literal["accepted", "rejected"]
    text: str = Field(
        description="accepted: what you changed. rejected: why your result is right as it is."
    )
    file: str = Field("", description="rejected: path of the file that shows it.")
    quote: str = Field("", description="rejected: the exact passage in that file.")


class Challenges(BaseModel):
    """One round of challenges with its answers, as the program keeps it."""

    summary: str = ""
    asked: dict[str, Challenge] = {}  # numbered by code: CH-1, CH-2, ...
    dropped: list[str] = []  # their quote does not exist
    answers: list[ChallengeAnswer] = []
    changed: bool = False  # the author changed its result or a file while answering

    @property
    def rejected(self) -> list[tuple[str, Challenge, ChallengeAnswer]]:
        """Where the challenger and the author still disagree."""
        return [
            (answer.id, self.asked[answer.id], answer)
            for answer in self.answers
            if answer.decision == "rejected" and answer.id in self.asked
        ]


class CallRecord(BaseModel):
    role: str
    stage: str
    task: str = ""  # what the call was for, for example "pass 2, check"
    model: str
    answered_by: str = ""  # the model that answered, when it was another one
    effort: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0  # at API prices, also when a claude.ai plan covers it
    seconds: float = 0.0
    at: str = Field(default_factory=now)


class SkillsUsed(BaseModel):
    """The skills that the author of a turn read."""

    names: list[str] = Field(default_factory=list)


class Phase(StrEnum):
    """The parts of a stage's turn, in order. Each makes at most one agent call."""

    PLAN = "plan"  # the author says how it will do the job; only for stages that ask for it
    WORK = "work"  # the author does the job, or reacts to a failed gate or a challenge
    GATE = "gate"  # code checks the result
    CHALLENGE = "challenge"  # the Analyst, or for the design the attacker, questions it once
    REVIEW = "review"  # an independent reviewer reads it
    KNOWLEDGE = "knowledge"  # the files that the stage keeps in the repository
    FINISH = "finish"


class Progress(BaseModel):
    """How far the current turn has come, so that a pause never costs a finished agent call."""

    phase: Phase = Phase.WORK
    attempt: int = 1
    session: str | None = None  # the author's, to continue it
    session_cost: float = 0.0
    note: str = ""  # what the author has to react to
    plan: str = ""  # the checked plan of this turn, said again when the result is turned down
    answering: bool = False  # the note holds challenges
    pages: list[str] = []  # of the web, that the author may open and name as a source
    snapshot: str | None = None  # the clone after the last finished phase


class Run(BaseModel):
    id: int  # date and time, so that a number is not used again after a run is gone
    repo: str
    feature: str
    description: str
    scenario: str | None = None  # None = real agents
    full_auto: bool = False  # the run answers its questions itself, see `core/flow.py`
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)

    step: Step = Step.START
    status: Status = Status.RUNNING
    message: str = ""
    resume_at: str | None = None
    question: Question | None = None
    questions_asked: int = 0
    bugs_accepted: bool = False  # you chose to deliver although QA still finds bugs

    base_branch: str | None = None
    base_commit: str | None = None
    branch: str = ""
    spec_dir: str = ""
    delivered_branch: str | None = None
    dirty_ok: bool = False
    skipped_checks: list[str] = []

    round: int = 1  # Developer-QA round
    round_limit: int = 3
    call_limit: int = 40
    agent_calls: int = 0
    iterations: dict[str, int] = {}  # completed turns per stage
    feedback: dict[str, str] = {}  # waiting for the next turn of a stage
    checkpoint: str | None = None  # commit to return to when a step is repeated
    progress: Progress | None = None  # of the turn that is under way
    approved_story: int | None = None
    look: str = ""  # of the mockups, once you chose between two: "current" or "refreshed"
    approved_at: str | None = None
    accepted_at: str | None = None

    history_dir: str = ""  # the run's folder in `.agent-dev/history/` of your repository
    history_note: str = ""  # why that history is not written or not committed
    history_saved: bool = False  # it is complete, so the run's folder here can go

    usage: list[CallRecord] = []
    gates: list[GateResult] = []
    decisions: list[DecisionRecord] = []

    def latest_gate(self, stage: str, iteration: int | None = None) -> GateResult | None:
        for gate in reversed(self.gates):
            if gate.stage == stage and iteration in (None, gate.iteration):
                return gate
        return None
