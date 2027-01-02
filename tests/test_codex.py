"""The connection to Codex. A stand-in runs its commands: no test ever starts Codex."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from agent_dev.agents import codex
from agent_dev.agents.claude import ClaudeRunner
from agent_dev.agents.codex import CodexRunner, Done, strict
from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest, form_of
from agent_dev.core import engine
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached
from agent_dev.stages.challenges import ChallengeList
from agent_dev.stages.tech_design.contract import TechDesign

HEAD = "ref: refs/heads/feature"
ANSWER = {"summary": "The design holds.", "challenges": []}


class Standin:
    """Answers the try of the fence and the call. `sandbox` and `call` decide what comes back."""

    def __init__(self):
        self.commands = []
        self.prompt = ""
        self.form = {}
        self.sandbox = lambda command: Done(1, HEAD, "Access is denied.")
        self.call = self.answer

    def __call__(self, command, cwd, seconds, stdin):
        self.commands.append(list(command))
        if "sandbox" in command:
            return self.sandbox(command)
        self.prompt = stdin.read_text(encoding="utf-8")
        self.form = json.loads(option(command, "--output-schema").read_text(encoding="utf-8"))
        return self.call(command)

    def answer(self, command):
        option(command, "--output-last-message").write_text(json.dumps(ANSWER), encoding="utf-8")
        usage = {"input_tokens": 900, "output_tokens": 40}
        return Done(0, json.dumps({"type": "turn.completed", "usage": usage}), "")


def option(command, name):
    return Path(command[command.index(name) + 1])


def fails(message, kind="turn.failed"):
    line = {"type": kind, "error": {"message": message}, "message": message}
    return lambda command: Done(1, json.dumps(line), "")


@pytest.fixture
def clone(tmp_path):
    folder = tmp_path / "run 1" / "clone"
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "HEAD").write_text(HEAD + "\n", encoding="utf-8")
    return folder


def request(clone, role="design_attacker"):
    return AgentRequest(
        role=ROLES[role],
        stage="tech_design",
        part="challenge",
        iteration=1,
        attempt=1,
        system_prompt="Attack the design.",
        task="The design is in 03-tech-design.md.",
        output_model=ChallengeList,
        cwd=clone,
        spec_dir="docs/specs/x",
        model="gpt-6.2-sol",
        effort="medium",
        timeout_seconds=600,
    )


def run(clone, standin, role="design_attacker"):
    return CodexRunner(standin, ("codex",)).run(request(clone, role))


def test_a_call_is_fenced_in_and_takes_nothing_of_your_codex_setup(clone):
    standin = Standin()
    result = run(clone, standin)
    assert (result.output.summary, result.tokens_in, result.tokens_out) == (
        "The design holds.",
        900,
        40,
    )
    tried, called = standin.commands
    assert (tried[1], called[1]) == ("sandbox", "exec")
    assert codex.PROFILE in tried and codex.PROFILE in called
    for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", "--no-subagents"):
        assert flag in called
    assert 'approval_policy="never"' in called and "project_doc_max_bytes=0" in called
    assert option(called, "--web-search") == Path("disabled")
    assert "plugins" in called and "multi_agent" in called
    assert "Attack the design." in standin.prompt and "03-tech-design.md" in standin.prompt
    assert standin.form["additionalProperties"] is False


@pytest.mark.parametrize(
    ("sandbox", "message"),
    [
        # the sandbox let a file beside the clone through
        (lambda command: Done(0, HEAD + Path(command[-1]).read_text("ascii"), ""), "outside"),
        (lambda command: Done(1, "", "no sandbox on this computer"), "did not start"),
    ],
)
def test_nothing_is_sent_when_the_fence_does_not_hold(clone, sandbox, message):
    standin = Standin()
    standin.sandbox = sandbox
    with pytest.raises(EnvironmentFailure, match=message):
        run(clone, standin)
    assert [command[1] for command in standin.commands] == ["sandbox"]
    assert [path.name for path in clone.parent.iterdir()] == ["clone"]  # the bait is gone again


def test_a_role_that_writes_or_browses_never_runs_on_codex(clone):
    standin = Standin()
    with pytest.raises(EnvironmentFailure, match="cannot run on gpt-6.2-sol"):
        run(clone, standin, role="architect")
    assert not standin.commands


def test_the_limit_of_the_chatgpt_plan_pauses_the_run(clone):
    standin = Standin()
    standin.call = fails("You've hit your usage limit. Try again at Jan 2nd, 2027 3:05 PM.")
    with pytest.raises(PlanLimitReached) as limit:
        run(clone, standin)
    assert limit.value.resets_at == datetime(2027, 1, 2, 15, 5).astimezone()
    assert "ChatGPT plan" in str(limit.value)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (fails("401 Unauthorized", kind="error"), "codex login"),
        (fails("The model is not supported"), "not supported"),
        (lambda command: Done(0, "", ""), "without an answer"),
        (lambda command: Done(None, "", ""), "did not finish within 10 minutes"),
    ],
)
def test_a_call_without_an_answer_says_what_to_do(clone, call, message):
    standin = Standin()
    standin.call = call
    with pytest.raises(EnvironmentFailure, match=message):
        run(clone, standin)


def test_the_form_is_one_that_openai_takes():
    def objects(value):
        if isinstance(value, dict):
            if "properties" in value:
                yield value
            if "$ref" in value:
                assert len(value) == 1  # no keyword beside a reference
            assert "default" not in value
            for item in value.values():
                yield from objects(item)
        elif isinstance(value, list):
            for item in value:
                yield from objects(item)

    for model in (ChallengeList, TechDesign):
        found = list(objects(strict(form_of(model))))
        assert found
        for item in found:
            assert item["required"] == list(item["properties"])
            assert item["additionalProperties"] is False


def test_the_name_of_the_model_picks_the_connection(repo, settings):
    run = engine.new_run(str(repo), "Filter tasks by status", "Show only the open tasks.", None)
    pipeline = engine.Pipeline(engine.open_store(), run)
    assert isinstance(pipeline.runner("gpt-6.2-sol"), CodexRunner)
    assert isinstance(pipeline.runner("claude-opus-5-6"), ClaudeRunner)
