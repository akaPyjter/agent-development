from pydantic import BaseModel


class Criterion(BaseModel):
    id: str  # AC-1, AC-2, ...
    given: str
    when: str
    then: str
    rules: list[str] = []  # rules of the analysis it checks: R-1, R-2, ...


class LeftOutRule(BaseModel):
    rule: str
    reason: str


class EdgeCase(BaseModel):
    case: str
    expected: str


class UiElement(BaseModel):
    name: str
    testid: str = ""
    states: list[str] = []
    mockup: str = ""  # file name in the mockups folder


class Story(BaseModel):
    title: str
    user_story: str
    goal: str
    in_scope: list[str]
    out_of_scope: list[str]
    criteria: list[Criterion]
    edge_cases: list[EdgeCase] = []
    ui_elements: list[UiElement] = []
    mockups: list[str] = []
    assumptions: list[str] = []
    left_out: list[LeftOutRule] = []  # rules of the analysis that no criterion checks
