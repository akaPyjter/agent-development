"""What the Developer returns: first its plan, then its report.

The descriptions are part of the prompt. Code checks what it can, see `planning.py` and `stage.py`:
an empty list is a good answer, an unproven line is not.
"""

from typing import Literal

from pydantic import BaseModel, Field

from agent_dev.stages.tech_design.contract import Source

# --- the plan ---


class Reuse(BaseModel):
    what: str = Field(description="The function, component, class, pattern or library to use.")
    file: str = Field(description="The file that holds it, relative to the repository.")
    quote: str = Field(description="The line that declares it, copied.")
    use: str = Field(description="What it is used for in this feature.")


class NewCode(BaseModel):
    what: str = Field(description="A new function, module or component, with its file.")
    searched: str = Field(description="What you searched for, and where, to find it already there.")
    why_new: str = Field(description="Why the nearest existing thing does not fit.")


class Slice(BaseModel):
    text: str = Field(description="One piece of work that leaves the application working.")
    files: list[str] = Field(min_length=1, description="Every file it changes or adds.")
    covers: list[str] = Field(
        [], description="The AC-n of the story and SEC-n of the design that it fulfils."
    )


class PlannedTest(BaseModel):
    name: str = Field(description="The exact name of the test function, or its title.")
    file: str = Field(description="The file it goes into.")
    kind: Literal["unit", "integration"] = Field(
        description="integration: it calls the application the way its users or other parts do, "
        "such as over HTTP, with a database or with files."
    )
    catches: str = Field(description="What would have to break for it to fail.")
    covers: list[str] = Field([], description="The AC-n and SEC-n that it shows.")


class Cause(BaseModel):
    problem: str = Field(description="What was found wrong, or what the user asked to change.")
    file: str
    quote: str = Field(description="The line of today's code that causes it, copied.")
    cause: str = Field(description="Why that line leads to the problem.")
    test: str = Field("", description="The name of a planned test that fails without the fix.")
    untestable: str = Field("", description="Only without a test: why none can show it.")


class DevPlan(BaseModel):
    verdict: Literal["accepted", "blocked"] = Field(
        description="accepted: you attacked this plan, changed it where needed and would build it "
        "as it is. blocked: only the user can decide something that the work depends on."
    )
    summary: str = Field(description="How you will do it, in a few sentences.")
    reuse: list[Reuse] = []
    new: list[NewCode] = []
    slices: list[Slice] = Field([], description="In the order to build them.")
    tests: list[PlannedTest] = []
    guards: list[str] = Field(
        [], description="The paths of existing test files that fail if you break what you touch."
    )
    no_integration_test: str = Field("", description="Only without one: why there is none.")
    causes: list[Cause] = Field(
        [], description="Only in a turn that fixes or changes what was built: one each."
    )
    sources: list[Source] = Field(
        [], description="Every page of the web that changed something in this plan."
    )
    deviations: list[str] = Field(
        [], description="Where you will not do what the design says, and why."
    )
    weak_points: list[str] = Field(
        [], description="What you found when you attacked the plan, and what you did about it."
    )
    question: str = Field("", description="blocked: one precise question for the user.")


# --- the report ---


class ChangedCheck(BaseModel):
    file: str = Field(description="The file of the test, the configuration or the silenced line.")
    quote: str = Field(
        "",
        description="The added line that switches a check off, or the name of the removed test. "
        "Empty for an existing test that you changed.",
    )
    why: str = Field(description="Why this is right and not only makes a check pass.")


class DevReport(BaseModel):
    status: Literal["done", "blocked"]
    summary: str
    changes: list[str] = []
    deviations: list[str] = []
    changed_checks: list[ChangedCheck] = Field(
        [],
        description="Every existing test that you changed or removed, and every check that you "
        "switched off or loosened. The user sees them.",
    )
    learned: list[str] = Field(
        [],
        description="What surprised you in this application and would trip up the next feature. "
        "Often nothing.",
    )
    question: str = ""  # when blocked
