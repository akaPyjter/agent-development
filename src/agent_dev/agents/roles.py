"""The roles: what each may use and write, and whether it is connected to Claude yet.

The Analyst appears three times: it analyses the request, challenges the results of the others and
keeps the knowledge base. The Product Owner appears twice: it writes the story and keeps the
project files. So does the Architect: it designs and keeps CODE_STANDARDS.md. The technical design
has an attacker in place of the Analyst's challenge. Each has a prompt, a model and an effort of its
own.

`writes` and `never_writes` are globs relative to the clone. `{spec}` is the run's spec folder,
`{acceptance}` stands for the acceptance test globs from `.agent-dev.toml`, `{knowledge}` for
KNOWLEDGE_BASE.md and `{project}` for the files of `target/project_files.py`, such as SPEC.md. The
gates enforce them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from agent_dev.target.knowledge import is_knowledge_base
from agent_dev.target.profile import Profile
from agent_dev.target.project_files import is_project_file

READ = ("Read", "Glob", "Grep")
EDIT = ("Write", "Edit")
SHELL = ("Bash", "PowerShell")
WEB = ("WebSearch", "WebFetch")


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
                elif glob == "{knowledge}":
                    if is_knowledge_base(path):
                        return True
                elif glob == "{project}":
                    if is_project_file(path):
                        return True
                elif PurePosixPath(path).full_match(glob.replace("{spec}", spec_dir)):
                    return True
            return False

        return matches(self.writes) and not matches(self.never_writes)

    @property
    def has_shell(self) -> bool:
        return any(tool in SHELL for tool in self.tools)


ROLES: dict[str, Role] = {
    role.key: role
    for role in (
        Role("analyst", "ANALYST", "Analyst", (*READ, "WebSearch"), "dontAsk", real=True),
        Role("challenger", "ANALYST_CHALLENGE", "Analyst", READ, "dontAsk", real=True),
        Role("knowledge", "ANALYST_KNOWLEDGE", "Analyst", READ, "dontAsk", real=True),
        Role(
            "product_owner",
            "PRODUCT_OWNER",
            "Product Owner",
            (*READ, *EDIT, "WebSearch", "WebFetch"),
            "dontAsk",
            writes=("{spec}/mockups/**",),
            real=True,
        ),
        Role("product_files", "PRODUCT_OWNER_FILES", "Product Owner", READ, "dontAsk", real=True),
        Role(
            "architect",
            "ARCHITECT",
            "Architect",
            (*READ, "WebSearch", "WebFetch"),
            "dontAsk",
            real=True,
        ),
        Role(
            "standards",
            "ARCHITECT_STANDARDS",
            "Architect",
            (*READ, "WebSearch", "WebFetch"),
            "dontAsk",
            real=True,
        ),
        Role("design_attacker", "DESIGN_ATTACKER", "Design attacker", READ, "dontAsk", real=True),
        Role(
            "developer",
            "DEVELOPER",
            "Developer",
            (*READ, *EDIT, *SHELL, *WEB),
            "auto",
            writes=("**",),
            never_writes=(
                "{acceptance}",
                "{spec}/**",
                "{knowledge}",
                "{project}",
                ".agent-dev.toml",
                ".agent-dev/**",
                ".claude/**",
            ),
            real=True,
        ),
        Role(
            "qa",
            "QA",
            "QA",
            (*READ, *EDIT, *SHELL),
            "auto",
            writes=("{acceptance}", "{spec}/screenshots/**"),
        ),
        Role("story_reviewer", "STORY_REVIEWER", "Story reviewer", READ, "dontAsk", real=True),
        Role("design_reviewer", "DESIGN_REVIEWER", "Design reviewer", READ, "dontAsk", real=True),
        Role("code_reviewer", "CODE_REVIEWER", "Code reviewer", READ, "dontAsk"),
    )
}
