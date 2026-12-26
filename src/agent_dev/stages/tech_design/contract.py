from typing import Literal

from pydantic import BaseModel


class FileChange(BaseModel):
    path: str
    change: str
    new: bool = False


class PlanStep(BaseModel):
    text: str
    criteria: list[str] = []


class Verification(BaseModel):
    criterion: str
    how: str


class TechDesign(BaseModel):
    verdict: Literal["ready", "story_needs_change"]
    approach: str
    reason: str = ""  # why the story needs a change
    files: list[FileChange] = []
    steps: list[PlanStep] = []
    verification: list[Verification] = []
    risks: list[str] = []
    sources: list[str] = []
