"""`.agent-dev.toml`: how to set up, check and run the target repository."""

from __future__ import annotations

import tomllib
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
    return Profile(**values, acceptance_tests=tuple(globs), reference_feature=reference)
