"""`.agent-dev.toml`: how to set up, check and run the target repository."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent_dev.core.errors import EnvironmentFailure

PROFILE_FILE = ".agent-dev.toml"
COMMANDS = ("setup", "lint", "build", "test", "run", "acceptance")
DEFAULT_ACCEPTANCE_TESTS = ("tests/acceptance/**",)


class ProfileError(EnvironmentFailure):
    pass


@dataclass(frozen=True)
class Profile:
    setup: str | None = None
    lint: str | None = None
    build: str | None = None
    test: str | None = None
    run: str | None = None
    acceptance: str | None = None
    acceptance_tests: tuple[str, ...] = DEFAULT_ACCEPTANCE_TESTS
    reference_feature: str | None = None  # set only in the example app, for simulation
    copy: tuple[str, ...] = ()  # files outside git that the checks need, relative to the repository

    def is_acceptance_test(self, path: str) -> bool:
        return any(PurePosixPath(path).full_match(glob) for glob in self.acceptance_tests)


def load_profile(repo: Path) -> Profile:
    path = repo / PROFILE_FILE
    if not path.is_file():
        return Profile()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ProfileError(f"{PROFILE_FILE} cannot be read: {error}") from error
    commands = data.get("commands", {})
    values: dict[str, object] = {name: commands.get(name) or None for name in COMMANDS}
    globs = data.get("paths", {}).get("acceptance_tests", DEFAULT_ACCEPTANCE_TESTS)
    if not all(isinstance(value, str | None) for value in values.values()):
        raise ProfileError(f"{PROFILE_FILE}: every command must be a string")
    if not isinstance(globs, list | tuple) or not all(isinstance(g, str) for g in globs):
        raise ProfileError(f"{PROFILE_FILE}: paths.acceptance_tests must be a list of strings")
    reference = data.get("demo", {}).get("reference_feature")
    copy = data.get("paths", {}).get("copy", [])
    if not isinstance(copy, list) or not all(isinstance(name, str) for name in copy):
        raise ProfileError(f"{PROFILE_FILE}: paths.copy must be a list of strings")
    return Profile(
        **values, acceptance_tests=tuple(globs), reference_feature=reference, copy=tuple(copy)
    )


_HEADER = """\
# How agent-dev sets up and checks this repository. Confirmed when a run started; yours to change.
# {junit} stands for a file for the results of the tests, one by one.
# Files outside git that the checks need can be named too, relative to this folder:
#   [paths]
#   copy = [".env.test"]
# They are copied into the folder of the run, where the agents can read them.
"""


def write_profile(repo: Path, commands: Mapping[str, str]) -> None:
    """Write the commands that you confirmed. A JSON string is a TOML string too."""
    lines = [
        f"{name} = {json.dumps(commands[name], ensure_ascii=False)}"
        for name in COMMANDS
        if name in commands
    ]
    content = "\n".join([_HEADER, "[commands]", *lines, ""])
    (repo / PROFILE_FILE).write_text(content, encoding="utf-8", newline="\n")
