"""What the Analyst's passes return, and how the program keeps them.

The descriptions are part of the prompt: the agent reads them with the form it has to fill in.
"""

from typing import Literal

from pydantic import BaseModel, Field

from agent_dev.target.knowledge import KnowledgeChange

Kind = Literal["draft", "check", "final"]
Severity = Literal["major", "minor"]


# --- the story ---


class Fact(BaseModel):
    text: str = Field(description="One thing the application does or does not do today.")
    file: str = Field("", description="Path of the file that shows it, relative to the repository.")
    quote: str = Field("", description="The passage that shows it, copied from that file.")
    searched: str = Field(
        "",
        description="Only when something does not exist, instead of file and quote: what you "
        "searched for, and where.",
    )


class Example(BaseModel):
    given: str = Field(description="The situation, with real names, numbers and texts.")
    when: str = Field(description="One action of the user, or one event.")
    then: str = Field(description="What can be seen afterwards.")


class Rule(BaseModel):
    id: str = Field(pattern=r"^R-[1-9]\d*$", description="R-1, R-2, ... in the order of reading.")
    text: str = Field(
        description="One sentence that is always true of the finished feature, in its users' words."
    )
    examples: list[Example] = Field(
        min_length=1, description="The usual case first, then where the rule could be misread."
    )


class EdgeCase(BaseModel):
    case: str = Field(description="A situation outside the usual that a user can really get into.")
    expected: str = Field(description="What the user sees then.")


class Assumption(BaseModel):
    text: str = Field(description="What you decided without asking.")
    reason: str
    if_wrong: str = Field(description="What would have to be built differently.")


class StoryBrief(BaseModel):
    title: str = Field(description="What the user can do afterwards, in a few words.")
    user_story: str = Field(description="As a <who>, I want <what>, so that <why>.")
    problem: str = Field(description="What goes wrong today, for whom, and how they cope with it.")
    today: list[Fact] = Field(
        min_length=1, description="What the application does today where the feature touches it."
    )
    rules: list[Rule] = Field(min_length=1)
    edge_cases: list[EdgeCase] = []
    in_scope: list[str] = Field(min_length=1)
    out_of_scope: list[str] = Field(
        min_length=1, description="What a reader could expect to be included and is not."
    )
    quality: list[str] = Field(
        [],
        description="Only when it matters here: speed, size, access or privacy as a number or a "
        "visible result.",
    )
    assumptions: list[Assumption] = []


# --- the verdict ---


class Objection(BaseModel):
    severity: Severity = Field(
        description="major: ignoring it leads to wasted or harmful work. minor: worth knowing."
    )
    text: str
    suggestion: str = Field("", description="What to do instead.")


class Analysis(BaseModel):
    """What the first and the last pass have in common."""

    verdict: Literal["go", "reject", "too_big"] = Field(
        description="go: build it as the story says, no major objection is left. reject: building "
        "it would be a mistake. too_big: several stories; `story` then describes only the first."
    )
    summary: str = Field(
        description="Two to four sentences for someone who reads nothing else: what gets built, "
        "for whom, why, and the most important thing you found out."
    )
    objections: list[Objection] = []
    simpler_alternative: str = Field(
        "", description="A clearly smaller change with most of the benefit, when there is one."
    )
    split: list[str] = Field(
        [], description="too_big: the parts in the order to build them, each useful by itself."
    )
    story: StoryBrief | None = Field(None, description="Always, except with `reject`.")
    knowledge: list[KnowledgeChange] = Field(
        [], description="Changes to KNOWLEDGE_BASE.md. Often none."
    )


class OpenQuestion(BaseModel):
    id: str = Field(pattern=r"^Q-[1-9]\d*$", description="Q-1, Q-2, ... the weightiest first.")
    question: str = Field(
        description="One complete question that makes sense without the analysis."
    )
    why: str = Field(description="What gets built differently depending on the answer.")
    options: list[str] = Field(
        min_length=2, max_length=4, description="Answers to pick from, each clear by itself."
    )
    recommended: str = Field(description="The option you would take, copied word for word.")


class Draft(Analysis):
    questions: list[OpenQuestion] = Field(
        [], max_length=5, description="What only the user can decide. Often none."
    )


# --- the checks ---


class Correction(BaseModel):
    severity: Severity = Field(
        description="major: built as written, the feature would do the wrong thing, or the "
        "verdict is wrong. minor: a developer or tester would have to ask."
    )
    file: str = Field(description="Path of the file you quote: the analysis itself or the code.")
    quote: str = Field(
        description="The passage that is wrong or proves it, copied. For something missing: the "
        "passage it belongs to."
    )
    problem: str = Field(description="What is wrong or missing.")
    consequence: str = Field(description="What would be built or tested wrongly if it stays.")
    proposal: str = Field(description="The text to use instead, ready to be taken over.")


class Ruling(BaseModel):
    correction: str = Field(description="The number of an earlier correction, for example 2.1.")
    ruling: Literal["confirmed", "refuted"]
    reason: str = Field(description="What in the code, the request or the answers shows it.")


class CheckReport(BaseModel):
    summary: str = Field(description="What you looked at and what you found, in a few sentences.")
    rulings: list[Ruling] = Field(
        [], description="One for every major correction that your task lists."
    )
    corrections: list[Correction] = Field([], description="Only new ones. None is a good result.")
    another_check: bool = Field(
        description="Whether another analyst should look once more before the last pass."
    )
    focus: str = Field("", description="With another_check: what to look at, and why it is open.")


# --- the last pass ---


class Resolution(BaseModel):
    correction: str = Field(description="The number of a correction, for example 2.1.")
    decision: Literal["applied", "rejected"]
    reason: str = Field(description="Where it went, or why the draft was right.")


class FinalAnalysis(Analysis):
    resolutions: list[Resolution] = Field(
        [], description="One for every correction of the checks, also the refuted ones."
    )


# --- what the program keeps ---


class AnalysisPass(BaseModel):
    """One pass. Exactly one of `draft`, `check` and `final` is set."""

    kind: Kind
    model: str
    why: str = ""  # why the loop made this pass
    draft: Draft | None = None
    check: CheckReport | None = None
    final: FinalAnalysis | None = None
    corrections: dict[str, Correction] = {}  # numbered by code: pass.number
    dropped: list[str] = []  # corrections whose quote does not exist

    @property
    def analysis(self) -> Analysis | None:
        return self.final or self.draft
