"""Commands for a repository without `.agent-dev.toml`, guessed from its files.

Only a proposal: you confirm or correct it before any of them runs.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_dev.target.manifests import names_in

ASKED = ("setup", "lint", "build", "test")
_NOT_PROJECTS = frozenset(("node_modules", "dist", "build", "vendor", "venv"))


@dataclass(frozen=True)
class Suggestion:
    commands: dict[str, str]  # of `ASKED`, without those it has no idea about
    found: tuple[str, ...]  # the manifests that it read


def suggest(repo: Path) -> Suggestion:
    """Python and Node projects in the folder and in the folders right below it."""
    below = sorted(
        folder
        for folder in repo.iterdir()
        if folder.is_dir() and not folder.name.startswith(".") and folder.name not in _NOT_PROJECTS
    )
    parts: dict[str, list[str]] = {name: [] for name in ASKED}
    found: list[str] = []
    workspaces = "workspaces" in _json(repo / "package.json")  # they are installed at the root
    for folder in (repo, *below):
        where = "" if folder == repo else folder.name
        if " " in where:
            where = f'"{where}"'
        for manifest, read in (("pyproject.toml", _python), ("package.json", _node)):
            if (folder / manifest).is_file() and not (workspaces and where and read is _node):
                found.append((folder / manifest).relative_to(repo).as_posix())
                read(folder, where, parts)
    if not found and (repo / "requirements.txt").is_file():
        found.append("requirements.txt")
        _requirements(repo, parts)
    commands = {name: " && ".join(parts[name]) for name in ASKED if parts[name]}
    return Suggestion(commands, tuple(found))


def _toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tested(folder: Path, libraries: set[str], tools: dict[str, Any]) -> bool:
    return "pytest" in tools or "pytest" in libraries or (folder / "tests").is_dir()


def _python(folder: Path, where: str, parts: dict[str, list[str]]) -> None:
    manifest = folder / "pyproject.toml"
    tools = _toml(manifest).get("tool", {})
    libraries = names_in("pyproject.toml", manifest.read_text("utf-8", errors="replace"))
    uv = f"uv --directory {where}" if where else "uv"
    parts["setup"].append(f"{uv} sync")
    if "ruff" in tools or "ruff" in libraries:
        parts["lint"].append(f"{uv} run ruff check .")
    if "mypy" in tools or "mypy" in libraries:
        target = "" if tools.get("mypy", {}).get("files") else " ."
        parts["lint"].append(f"{uv} run mypy{target}")
    if _tested(folder, libraries, tools):
        parts["test"].append(f"{uv} run pytest --junitxml={{junit}}")


def _requirements(repo: Path, parts: dict[str, list[str]]) -> None:
    text = (repo / "requirements.txt").read_text("utf-8", errors="replace")
    libraries = names_in("requirements.txt", text)
    parts["setup"].append("uv venv --allow-existing && uv pip install -r requirements.txt")
    if "ruff" in libraries:
        parts["lint"].append("uv run --no-project ruff check .")
    if _tested(repo, libraries, {}):
        parts["test"].append("uv run --no-project pytest --junitxml={junit}")


def _node(folder: Path, where: str, parts: dict[str, list[str]]) -> None:
    manifest = _json(folder / "package.json")
    scripts = manifest.get("scripts", {})
    libraries = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
    if (folder / "pnpm-lock.yaml").is_file():
        tool = f"pnpm --dir {where}" if where else "pnpm"
        install, options = f"{tool} install --frozen-lockfile", ""
    elif (folder / "yarn.lock").is_file():
        tool = f"yarn --cwd {where}" if where else "yarn"
        install, options = f"{tool} install --frozen-lockfile", ""
    else:
        tool = f"npm --prefix {where}" if where else "npm"
        install = f"{tool} ci" if (folder / "package-lock.json").is_file() else f"{tool} install"
        options = " --"  # npm gives the script only what follows it
    parts["setup"].append(install)
    for script, command in (("lint", "lint"), ("typecheck", "lint"), ("build", "build")):
        if script in scripts:
            parts[command].append(f"{tool} run {script}")
    if "test" in scripts and "no test specified" not in str(scripts["test"]):
        report = ""
        if "vitest" in libraries:
            report = f"{options} --reporter=default --reporter=junit --outputFile.junit={{junit}}"
        parts["test"].append(f"{tool} run test{report}")
