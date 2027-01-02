"""The one interface between the pipeline and whatever answers as an agent."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from agent_dev.agents.roles import Role
from agent_dev.target.profile import Profile

# plan: how the author will do its job | work: the job | answer: its reply to the challenges
# knowledge, files: keeping the files of the repository
Part = Literal["plan", "work", "answer", "challenge", "review", "knowledge", "files"]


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
    profile: Profile | None = None  # for a role with a shell: what it may write depends on it
    skills: tuple[str, ...] = ()  # of `agents/skills.py`, that it may read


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
    refused: tuple[str, ...] = ()  # commands and writes that the fence around its shell stopped
    skills: tuple[str, ...] = ()  # the ones it read


def form_of(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema of an answer, without the titles that only repeat the names.

    It travels on a command line, where Windows allows 32,767 characters.
    """

    def untitled(value: Any) -> Any:
        if isinstance(value, list):
            return [untitled(item) for item in value]
        if not isinstance(value, dict):
            return value
        kept = {}
        for key, item in value.items():
            if key in ("properties", "$defs"):  # their keys are names, not keywords
                kept[key] = {name: untitled(sub) for name, sub in item.items()}
            elif key != "title":
                kept[key] = untitled(item)
        return kept

    return untitled(model.model_json_schema())


class AgentRunner(Protocol):
    def run(self, request: AgentRequest) -> AgentResult:
        """Return the agent's structured answer.

        Raises PlanLimitReached, EnvironmentFailure or SessionLost. None of them counts as an
        attempt.
        """
        ...
