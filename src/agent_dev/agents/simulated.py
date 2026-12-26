"""Prepared answers instead of Claude, so the whole pipeline can run without spending anything.

The answers, patches and tests of the reference feature are in `examples/<feature>/`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached

LIMIT_PAUSE = timedelta(minutes=2)


def load_scenarios(reference: Path) -> dict[str, Any]:
    return tomllib.loads((reference / "scenarios.toml").read_text(encoding="utf-8"))


def _fill(value: Any, placeholders: dict[str, str]) -> Any:
    if isinstance(value, str):
        for key, replacement in placeholders.items():
            value = value.replace(key, replacement)
        return value
    if isinstance(value, list):
        return [_fill(item, placeholders) for item in value]
    if isinstance(value, dict):
        return {key: _fill(item, placeholders) for key, item in value.items()}
    return value


def _apply_patch(patch: Path, cwd: Path) -> None:
    content = patch.read_bytes().replace(b"\r\n", b"\n")

    def git_apply(*options: str) -> subprocess.CompletedProcess[bytes]:
        command = ["git", "apply", "--whitespace=nowarn", *options]
        return subprocess.run(command, cwd=cwd, input=content, capture_output=True)

    if git_apply("--reverse", "--check").returncode == 0:
        return  # already applied
    result = git_apply()
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace")
        raise EnvironmentFailure(f"The example patch {patch.name} does not apply:\n{message}")


class SimulatedRunner:
    def __init__(self, reference: Path, scenario: str, run_dir: Path, delay: float) -> None:
        data = load_scenarios(reference)
        if scenario not in data["scenarios"]:
            raise EnvironmentFailure(f"There is no simulation scenario {scenario!r}")
        self.reference = reference
        self.scenario = data["scenarios"][scenario]
        self.defaults = data["defaults"]
        self.answers = data["answers"]
        self.run_dir = run_dir
        self.delay = delay

    def run(self, request: AgentRequest) -> AgentResult:
        role = request.role.key
        marker = self.run_dir / "simulated-limit-hit"
        if self.scenario.get("limit_before") == role and not marker.exists():
            marker.touch()
            raise PlanLimitReached(datetime.now().astimezone() + LIMIT_PAUSE)

        time.sleep(self.delay)
        sequence = self.scenario.get(role) or self.defaults[role]
        answer = self.answers[sequence[min(request.iteration, len(sequence)) - 1]]
        placeholders = {"{spec}": request.spec_dir, "{feedback}": request.feedback}

        if patch := answer.get("patch"):
            _apply_patch(self.reference / patch, request.cwd)
        for copy in answer.get("copy", []):
            target = request.cwd / _fill(copy["to"], placeholders)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.reference / copy["from"], target)
        if append := answer.get("append"):
            with (request.cwd / append["file"]).open("a", encoding="utf-8", newline="\n") as file:
                file.write(_fill(append["text"], placeholders))

        data = json.loads((self.reference / answer["output"]).read_text(encoding="utf-8"))
        output = request.output_model.model_validate(_fill(data, placeholders))
        return AgentResult(output, session_id=f"simulated-{role}-{request.iteration}")
