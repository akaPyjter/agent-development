from pydantic import BaseModel

from agent_dev.target.project_files import ProjectReport


class DeliveryReport(ProjectReport):
    """What came of SPEC.md and the backlog."""

    # the commit before the first delivery of the run: a later one begins with its files again
    base: str


class DeliveryFacts(BaseModel):
    """What the delivery document shows. Code collects it; no agent writes it."""

    changed_files: dict[str, str]  # path -> A, M or D
    open_findings: list[str]
    disagreements: list[str]  # challenges of the Analyst that an author rejected
    open_bugs: list[str]
    developer_notes: list[str]
    open_risks: list[str] = []  # of the design
    open_protections: list[str] = []  # no passing test shows them
