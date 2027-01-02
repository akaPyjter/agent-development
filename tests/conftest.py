"""A small repository, and a run on it that a test moves forward step by step.

The commands of the repository are stand-ins that need no installation. The real ones run when you
walk a scenario in the panel.
"""

import shutil
import sys
from pathlib import Path

import pytest

from agent_dev.cli import demo
from agent_dev.core import engine
from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.models import Decision
from agent_dev.target import history
from agent_dev.target.workspace import git

PROFILE = f"""
[commands]
test = '"{sys.executable}" -c pass'
acceptance = '"{sys.executable}" acceptance.py {{junit}}'

[paths]
acceptance_tests = ["tests/acceptance/**"]

[demo]
reference_feature = "filter-tasks"
"""
# reports every acceptance test as passed
ACCEPTANCE = """
import re, sys
from pathlib import Path
cases = "".join(f'<testcase classname="{f.stem}" name="{n}"/>'
                for f in Path("tests/acceptance").glob("test_*.py")
                for n in re.findall(r"def (test_\\w+)", f.read_text(encoding="utf-8")))
Path(sys.argv[1]).write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
"""
DESCRIPTION = (
    "The task list gets long and finished tasks are in the way. I want to show all tasks,\n"
    "only the open ones or only the finished ones."
)


@pytest.fixture(scope="session")
def example_repo(tmp_path_factory):
    repo = tmp_path_factory.mktemp("example") / "todo-app"
    demo(str(repo))
    (repo / ".agent-dev.toml").write_text(PROFILE, encoding="utf-8", newline="\n")
    (repo / "acceptance.py").write_text(ACCEPTANCE, encoding="utf-8", newline="\n")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "Stand-ins for the commands")
    return repo


@pytest.fixture
def repo(example_repo, tmp_path):
    return Path(shutil.copytree(example_repo, tmp_path / "todo-app"))


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Your `.env` stays out of the tests. Call it with settings to change."""
    file = tmp_path / "env"
    monkeypatch.setenv("AGENT_DEV_ENV_FILE", str(file))
    monkeypatch.setenv("AGENT_DEV_SIM_DELAY", "0")
    values = {"WORKSPACE_DIR": (tmp_path / "ws").as_posix()}

    def change(**changes):
        values.update(changes)
        file.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

    change()
    return change


def name_of(request):
    """The name of a call, as in `scenarios.toml`."""
    if request.part in ("work", "review"):
        return request.role.key
    return f"{request.part}_{request.stage}"


class Script:
    """The simulated agents, except where a test puts something else in their place."""

    def __init__(self):
        self.instead = {}  # name of a call -> what its next calls do, in order
        self.requests = []
        self.simulated = None

    def run(self, request):
        self.requests.append(request)
        waiting = self.instead.get(name_of(request), [])
        action = waiting.pop(0) if waiting else None
        if isinstance(action, Exception):
            raise action
        return action(request) if action else self.simulated.run(request)

    @property
    def calls(self):
        return [name_of(request) for request in self.requests]

    def asked(self, name):
        return [request for request in self.requests if name_of(request) == name]


class Driver:
    def __init__(self, repo, run, script):
        self.repo, self.id, self.script = repo, run.id, script
        self.store = engine.open_store()

    @property
    def run(self):
        """The run, also after its folder is gone: then from the history in the repository."""
        try:
            return self.store.load(self.id)
        except KeyError:
            return next(e.run for e in history.entries([self.repo]) if e.run.id == self.id)

    def advance(self):
        engine.advance(self.id)
        return self.run

    def decide(self, action, text="", **answers):
        """Answer the open question. `Q_1` stands for the answer field Q-1."""
        fields = {key.replace("_", "-"): value for key, value in answers.items()}
        question = self.run.question.id
        self.store.add_decision(
            self.id, Decision(question_id=question, action=action, text=text, answers=fields)
        )
        return self.advance()

    def document(self, name):
        return next(self.store.clone_dir(self.id).glob(f"docs/specs/*/{name}")).read_text(
            encoding="utf-8"
        )

    def output(self, name, model):
        stage, _, number = name.rpartition("-")
        return self.store.load_output(self.id, stage, int(number), model)


def scripted(monkeypatch):
    script = Script()
    original = engine.Pipeline.runner

    def runner(pipeline, model=""):
        # a run with real agents gets prepared answers too: no test ever asks Claude or Codex
        run = pipeline.run.model_copy(update={"scenario": pipeline.run.scenario or "happy"})
        script.simulated = original(engine.Pipeline(pipeline.store, run))
        return script

    monkeypatch.setattr(engine.Pipeline, "runner", runner)
    # the try of the shell fence would ask Claude
    monkeypatch.setattr(engine.fence, "require", lambda *_: None)
    return script


@pytest.fixture
def start(repo, settings, monkeypatch):
    """`start("happy")` creates a run. Its `script` can replace single answers of the agents."""
    script = scripted(monkeypatch)

    def create(scenario="happy", full_auto=False):
        run = engine.new_run(str(repo), "Filter tasks by status", DESCRIPTION, scenario, full_auto)
        return Driver(repo, run, script)

    return create


@pytest.fixture(scope="session")
def analysed(example_repo, tmp_path_factory):
    """A run whose analysis is done, kept to be copied: that saves most tests half their time."""
    folder = tmp_path_factory.mktemp("analysed")
    repo = Path(shutil.copytree(example_repo, folder / "todo-app"))
    (folder / "env").write_text(f"WORKSPACE_DIR={(folder / 'ws').as_posix()}\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AGENT_DEV_ENV_FILE", str(folder / "env"))
        patch.setenv("AGENT_DEV_SIM_DELAY", "0")
        script = scripted(patch)
        script.instead["product_owner"] = [EnvironmentFailure("stop here")]
        run = engine.new_run(str(repo), "Filter tasks by status", DESCRIPTION, "happy")
        engine.advance(run.id)
    return folder


@pytest.fixture
def at_story(analysed, tmp_path, settings, monkeypatch):
    """A run that goes on with the Product Owner."""
    repo = Path(shutil.copytree(analysed / "todo-app", tmp_path / "todo-app"))
    shutil.copytree(analysed / "ws", tmp_path / "ws")
    store = engine.open_store()
    run = store.list_runs()[0]
    run.repo = str(repo)
    store.save(run)
    return Driver(repo, run, scripted(monkeypatch))
