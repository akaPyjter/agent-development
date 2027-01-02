"""Which libraries does a repository depend on, by its manifests?"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from agent_dev.target.workspace import all_files, file_at, files_at

_REQUIREMENTS = re.compile(r"^requirements[^/]*\.txt$")


def normalized(name: str) -> str:
    """One form for a library name: as PyPI compares them; npm names are lower case anyway."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name
    if "node_modules" in PurePosixPath(path).parts:
        return False
    return name in ("pyproject.toml", "package.json") or bool(_REQUIREMENTS.match(name))


def _requirement(text: str) -> str:
    """The name in `requests[socks]>=2; python_version>'3'`."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", text)
    return match[1] if match else ""


def names_in(path: str, text: str) -> set[str]:
    """The libraries that one manifest names."""
    name = PurePosixPath(path).name
    found: list[str] = []
    try:
        if name == "package.json":
            data = json.loads(text)
            kinds = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
            found = [library for kind in kinds for library in data.get(kind, {})]
        elif name == "pyproject.toml":
            data = tomllib.loads(text)
            project = data.get("project", {})
            lists: list[Iterable[object]] = [project.get("dependencies", [])]
            lists += project.get("optional-dependencies", {}).values()
            lists += data.get("dependency-groups", {}).values()
            lists.append(data.get("tool", {}).get("uv", {}).get("dev-dependencies", []))
            found = [
                _requirement(item) for group in lists for item in group if isinstance(item, str)
            ]
        else:
            lines = (line.split("#")[0].strip() for line in text.splitlines())
            found = [_requirement(line) for line in lines if line and not line.startswith("-")]
    except (tomllib.TOMLDecodeError, ValueError, AttributeError, TypeError):
        return set()  # the checks of the repository will say that it is broken
    return {normalized(library) for library in found if library}


def _declared(files: Iterable[tuple[str, str | None]]) -> set[str]:
    return set().union(*(names_in(path, text or "") for path, text in files))


def new_dependencies(clone: Path, since: str) -> set[str]:
    """Libraries that a manifest names now and none named at `since`."""
    before = _declared(
        (path, file_at(clone, since, path)) for path in files_at(clone, since) if _is_manifest(path)
    )
    now = _declared(
        (path, (clone / path).read_text(encoding="utf-8", errors="replace"))
        for path in all_files(clone)
        if _is_manifest(path) and (clone / path).is_file()
    )
    return now - before
