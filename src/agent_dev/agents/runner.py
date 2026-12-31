"""The one interface between the pipeline and whatever answers as an agent."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel

from agent_dev.agents.roles import Role

# work: the author's own job | answer: its reply to the Analyst's challenges
# knowledge, files: keeping the files of the repository
Part = Literal["work", "answer", "challenge", "review", "knowledge", "files"]


@dataclass(frozen=True)
class AgentRequest:
    role: Role
    stage: str
    part: Part
    iteration: int  # 1 for the stage's first turn in this run
    attempt: int  # above 1 when the gate rejected the previous answer
    system_prompt: str
    task: str
    output_model: type[BaseModel]
    cwd: Path  # the run's clone
    spec_dir: str
    model: str
    effort: str
    timeout_seconds: int
    feedback: str = ""
    resume: str | None = None  # session to continue
    pages: tuple[str, ...] = ()  # of the web, that it may open without a search


@dataclass(frozen=True)
class AgentResult:
    output: BaseModel
    session_id: str | None = None
    model: str = ""  # the one that answered; empty when it is not known
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0  # of the whole session, with the calls before this one
    note: str = ""  # something you should see in the run's events
    pages: tuple[str, ...] = ()  # of the web, that it may name as a source


class AgentRunner(Protocol):
    def run(self, request: AgentRequest) -> AgentResult:
        """Return the agent's structured answer.

        Raises PlanLimitReached, EnvironmentFailure or SessionLost. None of them counts as an
        attempt.
        """
        ...
