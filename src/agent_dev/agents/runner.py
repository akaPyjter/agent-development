"""The one interface between the pipeline and whatever answers as an agent."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from agent_dev.agents.roles import Role


@dataclass(frozen=True)
class AgentRequest:
    role: Role
    stage: str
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
    resume: str | None = None  # session to continue, for gate fixes


@dataclass(frozen=True)
class AgentResult:
    output: BaseModel
    session_id: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0


class AgentRunner(Protocol):
    def run(self, request: AgentRequest) -> AgentResult:
        """Return the agent's structured answer.

        Raises PlanLimitReached or EnvironmentFailure. Neither counts as an attempt.
        """
        ...
