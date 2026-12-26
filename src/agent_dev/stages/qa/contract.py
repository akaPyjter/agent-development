from typing import Literal

from pydantic import BaseModel


class CriterionResult(BaseModel):
    criterion: str
    status: Literal["pass", "fail"]
    screenshot: str = ""  # relative to the spec folder, for example screenshots/AC-2.png
    notes: str = ""


class Bug(BaseModel):
    title: str
    expected: str
    actual: str
    criterion: str = ""
    steps: list[str] = []


class QaReport(BaseModel):
    verdict: Literal["ok", "bugs", "blocked"]
    summary: str
    results: list[CriterionResult] = []
    bugs: list[Bug] = []
    question: str = ""  # when blocked


class Evidence(BaseModel):
    """Proof per criterion, collected by code and not by QA."""

    tests: dict[str, list[str]] = {}  # criterion -> names of passing tests
    screenshots: dict[str, str] = {}
