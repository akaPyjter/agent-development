from typing import Literal

from pydantic import BaseModel


class DevReport(BaseModel):
    status: Literal["done", "blocked"]
    summary: str
    changes: list[str] = []
    deviations: list[str] = []
    question: str = ""  # when blocked
