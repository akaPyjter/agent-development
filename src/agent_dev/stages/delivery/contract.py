from pydantic import BaseModel


class DeliveryFacts(BaseModel):
    """What the delivery document shows. Code collects it; no agent writes it."""

    changed_files: dict[str, str]  # path -> A, M or D
    open_findings: list[str]
    disagreements: list[str]  # challenges of the Analyst that an author rejected
    open_bugs: list[str]
    test_changes: list[str]
