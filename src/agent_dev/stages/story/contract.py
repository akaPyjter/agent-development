from pydantic import BaseModel


class Criterion(BaseModel):
    id: str  # AC-1, AC-2, ...
    given: str
    when: str
    then: str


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
