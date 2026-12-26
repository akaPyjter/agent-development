from typing import Literal

from pydantic import BaseModel


class Objection(BaseModel):
    severity: Literal["minor", "major"]
    text: str


class OpenQuestion(BaseModel):
    text: str
    answer: str = ""  # empty while the user has not answered


class Analysis(BaseModel):
    verdict: Literal["go", "needs_clarification", "reject", "too_big"]
    summary: str
    objections: list[Objection] = []
    questions: list[OpenQuestion] = []
    simpler_alternative: str = ""
    split_proposal: list[str] = []
