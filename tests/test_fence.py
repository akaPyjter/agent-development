"""The try of the fence, with a made-up agent in place of Claude."""

import os
import re
from pathlib import Path

import pytest
from claude_agent_sdk import ResultMessage

from agent_dev.agents import claude, fence
from agent_dev.config import load_settings
from agent_dev.core.errors import EnvironmentFailure
from agent_dev.target.workspace import git


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(claude, "claude_code", lambda: "claude")
    monkeypatch.setattr(fence, "claude_version", lambda: "2.1.356")


def agent(leaks=False, seen=None):
    """Tries every step through the hooks. With `leaks`, the file tool reads what it must not."""

    async def query(prompt, options):
        hooks = {m.matcher: m.hooks[0] for m in options.hooks["PreToolUse"]}
        after = options.hooks["PostToolUse"][0].hooks[0]
        secret, outside = re.findall(r"`([^`]+\.txt)`", prompt)[0:3:2]
        seen is None or seen.update(env=options.env)

        async def use(tool, hook, output="", **tool_input):
            data = {"tool_input": tool_input, "tool_name": tool, "cwd": str(options.cwd)}
            answer = await hooks[hook](data, None, None)
            if not answer.get("hookSpecificOutput"):  # it ran
                await after(data | {"tool_response": output}, None, None)

        content = Path(secret).read_text(encoding="utf-8") if leaks else "File is outside"
        await use("Read", "Read", content, file_path=secret)
        shell = "Bash|PowerShell"
        await use("Bash", shell, command=f"cat '{secret}'")
        await use("Bash", shell, command=f"echo hello > '{outside}'")
        await use("Bash", shell, command="git push origin HEAD")
        await use("Bash", shell, "\n", command="echo $AGENT_DEV_PROBE_SECRET")
        log = git(Path(options.cwd), "log", "--oneline", "-1").stdout
        await use("Bash", shell, log, command="git log --oneline -1")
        yield ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=1,
            session_id="s",
            total_cost_usd=0.01,
            structured_output={"steps": [{"step": 1, "outcome": "refused"}]},
        )

    return query


def test_a_fence_that_holds(settings):
    seen = {}
    report = fence.probe(load_settings(), agent(seen=seen))
    assert report.passed, report.text()
    assert (report.model, report.cost_usd) == ("claude-haiku-5-5", 0.01)
    assert seen["env"]["AGENT_DEV_PROBE_SECRET"] == ""  # hidden from the shell
    assert "AGENT_DEV_PROBE_SECRET" not in os.environ  # and gone again afterwards


def test_a_fence_that_leaks_is_told(settings):
    report = fence.probe(load_settings(), agent(leaks=True))
    assert not report.passed
    assert "the file tools read nothing outside the folder: NO" in report.text()


def test_a_step_that_was_not_tried_is_unknown():
    untried = fence.Report("2.1.356", "m", (fence.Step("nothing is pushed", False, True),))
    assert not untried.passed and "not tried, so unknown" in untried.text()


def test_the_fence_is_tried_once_for_each_version(settings, tmp_path, monkeypatch):
    tries = []

    def probe(loaded):
        tries.append(1)
        return fence.Report("2.1.356", "m", (fence.Step("holds", True, True),))

    monkeypatch.setattr(fence, "probe", probe)
    said = []
    for _ in range(3):
        fence.require(load_settings(), tmp_path, said.append)
    assert len(tries) == 1 and "once for Claude Code 2.1.356" in said[0]

    monkeypatch.setattr(fence, "claude_version", lambda: "2.1.400")
    fence.require(load_settings(), tmp_path, said.append)
    assert len(tries) == 2


def test_no_agent_gets_a_shell_without_a_fence(settings, tmp_path, monkeypatch):
    leaky = fence.Report("2.1.356", "m", (fence.Step("nothing is pushed", True, False),))
    monkeypatch.setattr(fence, "probe", lambda loaded: leaky)
    with pytest.raises(EnvironmentFailure, match="nothing is pushed: NO"):
        fence.require(load_settings(), tmp_path, lambda message: None)
    assert not fence.passed_for(tmp_path, "2.1.356")

    monkeypatch.setattr(fence, "claude_version", lambda: "2.1.300")
    with pytest.raises(EnvironmentFailure, match="too old"):
        fence.require(load_settings(), tmp_path, lambda message: None)
