"""What the Product Owner returns.

The descriptions are part of the prompt: the agent reads them with the form it has to fill in.
"""

from pydantic import BaseModel, Field


class Criterion(BaseModel):
    id: str = Field(description="AC-1, AC-2, ... in the order of reading.")
    given: str = Field(description="The starting state, with real names, numbers and texts.")
    when: str = Field(description="One action of the user, or one event.")
    then: str = Field(
        description="What can be seen afterwards: what a test or a screenshot compares."
    )
    rules: list[str] = Field(
        [], description="The rules of the analysis that it checks: R-1, R-2, ..."
    )


class LeftOutRule(BaseModel):
    rule: str = Field(description="A rule of the analysis that no criterion checks.")
    reason: str


class EdgeCase(BaseModel):
    case: str = Field(description="A situation outside the usual that a user can really get into.")
    expected: str = Field(description="What the user sees then.")


class UiElement(BaseModel):
    name: str
    testid: str = Field(description="Its data-testid, the same in the code and in the mockups.")
    states: list[str] = Field(
        [], description="For example chosen, empty, loading, error, disabled."
    )
    mockup: str = Field(description="File name of the mockup that shows it: filter-bar.html.")


class Refresh(BaseModel):
    """The second look, beside the one that follows the application of today."""

    changes: list[str] = Field(
        min_length=1,
        description="What looks different in the refreshed mockups, one thing each.",
    )
    cost: str = Field(
        description="What it adds to the work of the developer, compared with the current look."
    )
    stays: str = Field(description="Which parts of the application keep the look of today.")


class Assumption(BaseModel):
    text: str = Field(description="What you decided without asking.")
    reason: str
    if_wrong: str = Field(description="What would have to be built differently.")


class SpecLine(BaseModel):
    area: str = Field(
        description="The heading of SPEC.md it belongs under, such as 'Task list'. Use an "
        "existing heading when one fits."
    )
    text: str = Field(
        max_length=300,
        description="One behaviour of the application once this is built, in the present tense, "
        "as someone using it sees it.",
    )
    criteria: list[str] = Field(min_length=1, description="The criteria that prove it: AC-1, ...")
    replaces: str = Field(
        "", description="The number of the entry of SPEC.md that this makes false, such as S-4."
    )


class Source(BaseModel):
    url: str = Field(description="A page that a search returned, that you opened or were given.")
    takeaway: str = Field(description="What you took from it for this story, in one sentence.")


class Story(BaseModel):
    title: str = Field(description="What the user can do afterwards, in a few words.")
    user_story: str = Field(description="As a <who>, I want <what>, so that <why>.")
    goal: str = Field(description="The outcome for the user, not the list of changes.")
    in_scope: list[str]
    out_of_scope: list[str] = Field(
        description="What a reader could expect to be included and is not."
    )
    criteria: list[Criterion]
    edge_cases: list[EdgeCase] = []
    ui_elements: list[UiElement] = Field(
        [], description="Every new or changed thing that a user sees or operates."
    )
    mockups: list[str] = Field(
        [], description="The file names of the mockups. Empty only without a user interface."
    )
    refreshed: Refresh | None = Field(
        None, description="Only when your task asks for two looks and there are mockups."
    )
    spec: list[SpecLine] = Field(
        [], description="What SPEC.md will say about the application once this is built."
    )
    backlog_item: str = Field(
        "",
        description="The number of the backlog entry of PRODUCT.md that this story builds, such "
        "as P-3. Empty when there is none.",
    )
    assumptions: list[Assumption] = []
    left_out: list[LeftOutRule] = []
    sources: list[Source] = Field(
        [], description="Every page of the web that changed something in this story."
    )
    ideas: list[str] = Field(
        [],
        description="Worth building later, met while you looked around, and not part of this "
        "story. One sentence each.",
    )
    changes: list[str] = Field(
        [],
        description="Only when the story was sent back: what you changed, one thing each.",
    )
