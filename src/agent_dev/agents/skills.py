"""Which skills an agent gets, chosen by code: at most three a call.

The skills are reviewed copies in the local plugin `agent_dev/skills`, and `ORIGINS.md` there says
where each comes from. An agent reads one with the Skill tool of Claude Code.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import PurePosixPath

PLUGIN = "agent-dev"
_UI = frozenset(".html .htm .jinja .jinja2 .j2 .css .scss .less .jsx .tsx .vue .svelte".split())


def for_developer(part: str, fixing: bool, shows_ui: bool) -> tuple[str, ...]:
    """Planning looks up the documentation, and the cause in a round that fixes something.
    Building writes the tests first and simplifies at the end."""
    if part == "plan":
        names = ["docs-first", "debugging" if fixing else ""]
    else:
        third = "debugging" if fixing else "frontend" if shows_ui else ""
        names = ["test-first", "simplify", third]
    return tuple(f"{PLUGIN}:{name}" for name in names if name)


def changes_ui(files: Collection[str]) -> bool:
    return any(PurePosixPath(file).suffix.lower() in _UI for file in files)


def note(skills: tuple[str, ...]) -> str:
    """The part of a task that names them."""
    if not skills:
        return ""
    named = ", ".join(f"`{skill}`" for skill in skills)
    return (
        f"# Skills\n\nRead these with the Skill tool before you go on, unless you have: {named}. "
        "Where a skill and your task disagree, the task is right."
    )
