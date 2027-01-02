"""Problems that are not the fault of the agent's work, so no attempt is counted for them."""

from __future__ import annotations

from datetime import datetime


class EnvironmentFailure(Exception):
    """A tool, a command or a repository does not work. The run can be resumed."""

    session = ""  # the conversation of the agent that was cut off, when it can be continued


class SessionLost(EnvironmentFailure):
    """The conversation to continue does not exist any more. The author has to start afresh."""


class PlanLimitReached(Exception):
    """A plan, of Claude or of ChatGPT, has no capacity left until `resets_at`."""

    session = ""  # as in EnvironmentFailure

    def __init__(self, resets_at: datetime, plan: str = "Plan") -> None:
        super().__init__(f"{plan} usage limit reached, resets at {resets_at:%H:%M}")
        self.resets_at = resets_at


class CallLimitReached(Exception):
    """The run used all the agent calls you allowed."""
