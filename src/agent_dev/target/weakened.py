"""Did a change make the checks of the repository weaker?

A linter silenced, a test skipped, removed or rewritten, a tool reconfigured: each of them can make
a check pass without the code getting better. Code finds them in the diff; whoever made them has to
say why, and you see the reason.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent_dev.target.evidence import is_test_file
from agent_dev.target.workspace import changed_files, changed_lines, file_at

SOURCE_SUFFIXES = frozenset(
    ".py .js .jsx .ts .tsx .mjs .cjs .vue .svelte .go .rs .java .kt .cs .rb .swift .php".split()
)
# in any source file
_SILENCED = re.compile(
    r"#\s*noqa\b|#\s*type:\s*ignore|#\s*pyright:\s*ignore|#\s*ruff:\s*noqa|#\s*pragma:\s*no cover|"
    r"eslint-disable|@ts-ignore|@ts-expect-error|@ts-nocheck|biome-ignore|istanbul ignore|"
    r"c8 ignore|//\s*nolint|#\[ignore|@SuppressWarnings|NOSONAR"
)
# in test files: a test that does not run, or that keeps all others from running
_SKIPPED = re.compile(
    r"pytest\.mark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|unittest\.skip|@skip(If)?\b|"
    r"\b(it|test|describe)\.(skip|only|todo|fixme)\b|\b(xit|xdescribe|xtest)\(|\bt\.Skip\("
)
_TEST_NAME = re.compile(
    r"^\s*(?:async\s+)?def\s+(test\w*)\s*\(|^func\s+(Test\w+)\s*\(|"
    r"\b(?:it|test)(?:\.\w+)?\s*\(\s*(?P<q>['\"`])(?P<title>(?:\\.|(?!(?P=q)).)*)(?P=q)",
    re.MULTILINE,
)
_IMPORT = re.compile(r"^\s*(from\s+\S+\s+import\b|import\b)")
_CONFIG_FILES = re.compile(
    r"(^|/)(\.?ruff\.toml|mypy\.ini|\.flake8|pytest\.ini|tox\.ini|setup\.cfg|\.coveragerc|"
    r"\.eslintrc[^/]*|eslint\.config\.\w+|tsconfig[^/]*\.json|vitest\.config\.\w+|"
    r"jest\.config\.\w+|playwright\.config\.\w+|biome\.jsonc?|\.pre-commit-config\.yaml)$"
)
_PYPROJECT_TOOLS = ("ruff", "mypy", "pytest", "coverage", "pyright", "pylint", "flake8")
_PACKAGE_SCRIPTS = ("lint", "test", "typecheck", "build", "check")


@dataclass(frozen=True)
class Weakening:
    file: str
    what: str  # the added line, or the name of the test that is gone; empty for a whole file
    kind: str  # "switched off", "removed test", "changed test" or "changed configuration"

    def __str__(self) -> str:
        return f"{self.kind} in `{self.file}`" + (f": `{self.what[:120]}`" if self.what else "")


def names_of_tests(text: str) -> set[str]:
    """The names of the tests that a file declares: functions, or the titles that JS gives them."""
    return {
        match.group("title") or match.group(1) or match.group(2)
        for match in _TEST_NAME.finditer(text)
    }


def weakenings(
    clone: Path, since: str, exclude: list[str], skip: Collection[str] = ()
) -> list[Weakening]:
    """What the change since `since` did to the checks. `exclude` are folders to leave alone, and
    `skip` files that are judged elsewhere, such as the acceptance tests."""
    status = {
        path: state for path, state in changed_files(clone, since).items() if path not in skip
    }
    lines = changed_lines(clone, since, exclude)
    found: list[Weakening] = []
    for path, (added, _) in lines.items():
        if path not in status or PurePosixPath(path).suffix not in SOURCE_SUFFIXES:
            continue
        test = is_test_file(path)
        found += [
            Weakening(path, line.strip(), "switched off")
            for line in added
            if _SILENCED.search(line) or (test and _SKIPPED.search(line))
        ]
    found += _tests_gone(clone, since, status)
    for path, state in status.items():
        removed = lines.get(path, ([], []))[1]
        existing = state == "M" and is_test_file(path)
        if existing and any(line.strip() and not _IMPORT.match(line) for line in removed):
            found.append(Weakening(path, "", "changed test"))
        if _reconfigured(clone, since, path, state):
            found.append(Weakening(path, "", "changed configuration"))
    return found


def _read(clone: Path, path: str) -> str:
    file = clone / path
    return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""


def _tests_gone(clone: Path, since: str, status: Mapping[str, str]) -> list[Weakening]:
    """Tests that were there and are nowhere now. A test that moved to a changed file is not."""
    now: set[str] = set()
    for path in status:
        if is_test_file(path):
            now |= names_of_tests(_read(clone, path))
    gone = []
    for path, state in status.items():
        if state in "MD" and is_test_file(path):
            before = names_of_tests(file_at(clone, since, path) or "")
            gone += [Weakening(path, name, "removed test") for name in sorted(before - now)]
    return gone


def _reconfigured(clone: Path, since: str, path: str, state: str) -> bool:
    """A tool that checks the code is configured another way than before."""
    if _CONFIG_FILES.search(path):
        return True
    name = PurePosixPath(path).name
    if name not in ("pyproject.toml", "package.json"):
        return False
    before = file_at(clone, since, path) or ""
    return _tool_settings(name, before) != _tool_settings(name, _read(clone, path))


def _tool_settings(name: str, text: str) -> object:
    """The part of a manifest that configures the checks."""
    try:
        if name == "pyproject.toml":
            tools = tomllib.loads(text).get("tool", {})
            return {key: tools[key] for key in _PYPROJECT_TOOLS if key in tools}
        data = json.loads(text or "{}")
        scripts = data.get("scripts", {})
        kept = {key: scripts[key] for key in _PACKAGE_SCRIPTS if key in scripts}
        return kept, data.get("eslintConfig"), data.get("jest")
    except (tomllib.TOMLDecodeError, ValueError, AttributeError):
        return text  # unreadable: every change counts
