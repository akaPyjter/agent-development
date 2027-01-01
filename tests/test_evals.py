"""The evals ask Claude for what they measure and for nothing else. Here nobody asks Claude."""

import importlib
from pathlib import Path

import pytest

from agent_dev.agents.simulated import SimulatedRunner
from agent_dev.core import engine
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages.story.contract import Story

EVALS = Path(__file__).parents[1] / "evals"


@pytest.fixture
def asked(settings, tmp_path, monkeypatch):
    """The roles that the real Claude would be paid for."""
    roles = []

    class Claude(SimulatedRunner):
        def __init__(self, _settings):
            super().__init__(EXAMPLES_DIR / "filter-tasks", "happy", tmp_path, delay=0)

        def run(self, request):
            roles.append(request.role.key)
            return super().run(request)

    monkeypatch.syspath_prepend(EVALS)
    monkeypatch.setattr(engine, "ClaudeRunner", Claude)
    return roles


def test_the_eval_of_the_analyst_pays_for_the_analyst_only(asked, tmp_path):
    analyst = importlib.import_module("analyst")
    idea = analyst.IDEAS["good"]
    run = analyst.analyse(idea, tmp_path / "good")
    assert asked == ["analyst"] * 3
    assert analyst.report("good", idea, run, tmp_path / "out")  # the verdict is there all the same


def test_the_eval_of_the_reviewer_prepares_its_story_without_claude(asked, tmp_path):
    run = importlib.import_module("story").build(tmp_path / "review", "story_reviewer")
    assert engine.open_store().load_output(run.id, "story", 1, Story).criteria
    assert run.usage[-1].task == "story 1, answers the Analyst"  # the reviewer comes next
    assert asked == []
