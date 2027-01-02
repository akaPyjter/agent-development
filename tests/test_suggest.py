"""A repository without `.agent-dev.toml`: proposed commands, your answer, files outside git."""

import sys

import pytest

from agent_dev.core import engine, preflight
from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.models import DecisionRecord, Status
from agent_dev.target.profile import load_profile, write_profile
from agent_dev.target.suggest import Suggestion, suggest
from agent_dev.target.workspace import clone, copy_untracked, git, inspect_repo

OK = f'"{sys.executable}" -c pass'
BROKEN = f'"{sys.executable}" -c "exit(1)"'


def files(folder, **contents):
    """`files(folder, pyproject_toml=...)`: `__` is a slash, the last `_` a dot."""
    for name, content in contents.items():
        stem, _, suffix = name.replace("__", "/").rpartition("_")
        path = folder / f"{stem}.{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return folder


PYTHON = """
[project]
name = "x"
version = "0"
dependencies = []

[dependency-groups]
dev = ["pytest>=8", "ruff"]

[tool.mypy]
files = ["src"]
"""
NODE = """
{"scripts": {"dev": "vite", "build": "vite build", "lint": "eslint .", "typecheck": "tsc -b",
"test": "vitest run", "test:e2e": "playwright test"}, "devDependencies": {"vitest": "^3"}}
"""


def test_a_python_and_a_node_project_are_proposed_together(tmp_path):
    files(tmp_path, pyproject_toml=PYTHON, frontend__package_json=NODE)
    (tmp_path / "frontend" / "package-lock.json").write_text("{}", encoding="utf-8")
    found = suggest(tmp_path)
    assert found.found == ("pyproject.toml", "frontend/package.json")
    assert found.commands["setup"] == "uv sync && npm --prefix frontend ci"
    assert found.commands["lint"] == (
        "uv run ruff check . && uv run mypy && npm --prefix frontend run lint"
        " && npm --prefix frontend run typecheck"
    )
    assert found.commands["build"] == "npm --prefix frontend run build"
    assert found.commands["test"] == (
        "uv run pytest --junitxml={junit} && npm --prefix frontend run test -- "
        "--reporter=default --reporter=junit --outputFile.junit={junit}"
    )


def test_a_root_that_holds_workspaces_is_asked_alone(tmp_path):
    root = '{"workspaces": ["web"], "scripts": {"test": "node --test"}}'
    files(tmp_path, package_json=root, web__package_json=NODE, node_modules__x__package_json=NODE)
    found = suggest(tmp_path)
    assert found.found == ("package.json",)
    assert found.commands == {"setup": "npm install", "test": "npm run test"}


def test_a_plain_requirements_file_gets_an_environment_of_its_own(tmp_path):
    files(tmp_path, requirements_txt="fastapi\nruff\n", tests__test_x_py="def test_x(): pass\n")
    found = suggest(tmp_path)
    assert found.commands["setup"] == (
        "uv venv --allow-existing && uv pip install -r requirements.txt"
    )
    assert found.commands["lint"] == "uv run --no-project ruff check ."
    assert found.commands["test"] == "uv run --no-project pytest --junitxml={junit}"


def test_nothing_is_proposed_from_nothing(tmp_path):
    assert suggest(files(tmp_path, README_md="# x")) == Suggestion({}, ())


def test_a_written_profile_reads_back_as_written(tmp_path):
    commands = {"test": "py -c \"print('a\\b')\" # zażółć {junit}", "setup": "uv sync"}
    write_profile(tmp_path, commands)
    profile = load_profile(tmp_path)
    assert (profile.test, profile.setup, profile.lint) == (commands["test"], "uv sync", None)
    assert profile.copy == ()


def test_named_files_are_copied_and_never_committed(tmp_path):
    source = files(tmp_path / "source", README_md="x", data__seed_txt="1")
    git(source, "init", "--quiet")
    git(source, "add", "README.md")
    git(source, "commit", "--quiet", "-m", "start")
    (source / ".env.test").write_text("A=1", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("no", encoding="utf-8")
    target = tmp_path / "runs" / "1" / "repo"
    target.parent.mkdir(parents=True)
    clone(source, target, inspect_repo(source))

    names = [".env.test", "data\\seed.txt", "README.md"]
    refused = ["../outside.txt", str(outside), ".git/config", "missing.txt", "data"]
    assert copy_untracked(source, target, names + refused) == refused
    assert (target / ".env.test").read_text("utf-8") == "A=1"
    assert (target / "data" / "seed.txt").read_text("utf-8") == "1"
    assert git(target, "status", "--porcelain").stdout == ""


@pytest.fixture
def bare(repo):
    """The example app as a repository that says nothing about its commands."""
    (repo / ".agent-dev.toml").unlink()
    git(repo, "commit", "--quiet", "--all", "-m", "No profile")
    return repo


@pytest.fixture
def proposed(monkeypatch):
    """What the program proposes, in place of what it would guess from the files."""
    commands = {"setup": OK, "test": OK}
    found = Suggestion(commands, ("pyproject.toml",))
    monkeypatch.setattr(preflight, "suggest", lambda repo: found)
    return commands


def answer(run, action="use", **commands):
    run.decisions.append(
        DecisionRecord(
            stage="start",
            iteration=1,
            kind="profile",
            action=action,
            label=action,
            answers=commands,
        )
    )


def test_the_start_asks_for_commands_and_puts_them_on_the_branch(bare, settings, proposed):
    run = engine.new_run(str(bare), "Filter tasks", "Filter the tasks.", None)
    store = engine.open_store()
    outcome = preflight.run_preflight(run, store)
    assert outcome.result == "no_profile"
    assert [field.id for field in outcome.fields] == ["setup", "lint", "build", "test"]
    assert [field.default for field in outcome.fields] == [OK, "", "", OK]
    assert "proposed from pyproject.toml" in outcome.detail

    answer(run, setup="none", test=f"{OK}\n{OK}")
    outcome = preflight.run_preflight(run, store)
    assert outcome.result == "passed"
    profile = load_profile(store.clone_dir(run.id))
    assert (profile.setup, profile.test) == (None, f"{OK} && {OK}")
    clone_dir = store.clone_dir(run.id)
    assert git(clone_dir, "status", "--porcelain").stdout == ""
    assert "how to check" in git(clone_dir, "log", "-1", "--format=%s").stdout
    assert not (bare / ".agent-dev.toml").exists()  # your repository waits for the branch


def test_without_commands_nothing_is_written(bare, settings, proposed):
    run = engine.new_run(str(bare), "Filter tasks", "Filter the tasks.", None)
    store = engine.open_store()
    answer(run, "skip", setup=OK)
    assert preflight.run_preflight(run, store).result == "passed"
    assert not (store.clone_dir(run.id) / ".agent-dev.toml").exists()


def test_asking_to_check_again_asks_for_the_commands_again(bare, settings, proposed):
    run = engine.new_run(str(bare), "Filter tasks", "Filter the tasks.", None)
    answer(run, test=BROKEN, setup="none")
    run.decisions.append(
        DecisionRecord(stage="start", iteration=1, kind="baseline", action="retry", label="x")
    )
    outcome = preflight.run_preflight(run, engine.open_store())
    assert outcome.result == "no_profile"
    test = outcome.fields[-1]
    assert (test.default, test.options) == (BROKEN, [BROKEN, OK])  # what you said, then ours


class Stop:
    def run(self, request):
        raise EnvironmentFailure("no agents here")


def test_full_auto_takes_the_proposal_once_and_then_asks_you(start, bare, proposed, monkeypatch):
    proposed["setup"] = BROKEN
    monkeypatch.setattr(engine.Pipeline, "runner", lambda *_: Stop())
    drive = start(None, full_auto=True)
    run = drive.advance()
    assert (run.status, run.question.kind) == (Status.WAITING, "profile")
    assert "Setup failed" in run.question.message
    assert [(d.kind, d.action, d.auto) for d in run.decisions] == [("profile", "use", True)]

    run = drive.decide("use", setup="none")
    assert run.status == Status.FAILED  # the checks passed, and the Analyst was called
    assert run.latest_gate("start").passed
    assert load_profile(drive.store.clone_dir(run.id)).test == OK
