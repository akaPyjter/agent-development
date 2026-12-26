"""The eight roles: what each may use and write, and whether it is connected to Claude yet.

`writes` and `never_writes` are globs relative to the clone. `{spec}` is the run's spec folder and
`{acceptance}` stands for the acceptance test globs from `.agent-dev.toml`. The gates enforce them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from agent_dev.target.profile import Profile

READ = ("Read", "Glob", "Grep")
EDIT = ("Write", "Edit")
SHELL = ("Bash", "PowerShell")


@dataclass(frozen=True)
class Role:
    key: str
    job: str  # prefix of its settings in .env
    title: str
    tools: tuple[str, ...]
    permission_mode: str  # dontAsk: only the listed tools | auto: a classifier checks actions
    writes: tuple[str, ...] = ()
    never_writes: tuple[str, ...] = ()
    real: bool = False  # True once the role talks to Claude

    def may_write(self, path: str, spec_dir: str, profile: Profile) -> bool:
        def matches(globs: tuple[str, ...]) -> bool:
            for glob in globs:
                if glob == "{acceptance}":
                    if profile.is_acceptance_test(path):
                        return True
                elif PurePosixPath(path).full_match(glob.replace("{spec}", spec_dir)):
                    return True
            return False

        return matches(self.writes) and not matches(self.never_writes)


ROLES: dict[str, Role] = {
    role.key: role
    for role in (
        Role("analyst", "ANALYST", "Analyst", (*READ, "WebSearch"), "dontAsk"),
        Role(
            "product_owner",
            "PRODUCT_OWNER",
            "Product Owner",
            (*READ, *EDIT),
            "dontAsk",
            writes=("{spec}/mockups/**",),
        ),
        Role("architect", "ARCHITECT", "Architect", (*READ, "WebSearch", "WebFetch"), "dontAsk"),
        Role(
            "developer",
            "DEVELOPER",
            "Developer",
            (*READ, *EDIT, *SHELL),
            "auto",
            writes=("**",),
            never_writes=(
                "{acceptance}",
                "{spec}/**",
                ".agent-dev.toml",
                ".agent-dev/**",
                ".claude/**",
            ),
        ),
        Role(
            "qa",
            "QA",
            "QA",
            (*READ, *EDIT, *SHELL),
            "auto",
            writes=("{acceptance}", "{spec}/screenshots/**"),
        ),
        Role("story_reviewer", "STORY_REVIEWER", "Story reviewer", READ, "dontAsk"),
        Role("design_reviewer", "DESIGN_REVIEWER", "Design reviewer", READ, "dontAsk"),
        Role("code_reviewer", "CODE_REVIEWER", "Code reviewer", READ, "dontAsk"),
    )
}
