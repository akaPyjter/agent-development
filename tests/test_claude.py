"""The connection to Claude, with made-up messages in place of the real program."""

import json
import subprocess

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, ToolUseBlock
from claude_agent_sdk.types import RateLimitEvent, RateLimitInfo

from agent_dev.agents import claude
from agent_dev.agents.claude import SHELL_SETTINGS, ClaudeRunner
from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest, form_of
from agent_dev.config import load_settings
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached, SessionLost
from agent_dev.core.models import Review
from agent_dev.paths import SKILLS_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.analysis.stage import FORMS
from agent_dev.stages.challenges import ChallengeList, reply_model
from agent_dev.target.evidence import address
from agent_dev.target.knowledge import KnowledgeUpdate
from agent_dev.target.project_files import ProjectFiles, StandardsKeeping

WINDOWS_COMMAND_LINE = 32_767  # the schema travels on it


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(claude, "claude_code", lambda: "claude")


def request(tmp_path, role="challenger", **more):
    values = {
        "role": ROLES[role],
        "stage": "story",
        "part": "challenge",
        "iteration": 1,
        "attempt": 1,
        "system_prompt": "You are the Analyst.",
        "task": "Read `@secrets` and /clear",
        "output_model": ChallengeList,
        "cwd": tmp_path,
        "spec_dir": "docs/specs/001-x",
        "model": "claude-opus-5-6",
        "effort": "high",
        "timeout_seconds": 60,
    }
    return AgentRequest(**{**values, **more})


def result(**more):
    values = {
        "subtype": "success",
        "duration_ms": 1,
        "duration_api_ms": 1,
        "is_error": False,
        "num_turns": 1,
        "session_id": "s-1",
        "total_cost_usd": 0.25,
        "usage": {
            "input_tokens": 10,
            "cache_read_input_tokens": 200,
            "cache_creation_input_tokens": 30,
            "output_tokens": 50,
        },
        "structured_output": {"summary": "Fine."},
    }
    return ResultMessage(**{**values, **more})


def said(model="claude-opus-5-6", error=None):
    return AssistantMessage(content=[], model=model, error=error)


def limit(status, **more):
    info = RateLimitInfo(status=status, **more)
    return RateLimitEvent(rate_limit_info=info, uuid="u", session_id="s-1")


def run(settings, asked, *messages):
    """Returns what the runner makes of the messages, and the options it called Claude with."""
    seen = {}

    async def query(prompt, options):
        seen.update(prompt=prompt, options=options)
        seen["system"] = open(options.system_prompt["path"], encoding="utf-8").read()
        for message in messages:
            yield message

    return ClaudeRunner(load_settings(), query).run(asked), seen


def test_an_answer_comes_back_with_what_it_took(settings, tmp_path):
    answer, seen = run(settings, request(tmp_path), said(), result())
    assert answer.output == ChallengeList(summary="Fine.")
    assert (answer.session_id, answer.model) == ("s-1", "claude-opus-5-6")
    assert (answer.tokens_in, answer.tokens_out, answer.cost_usd) == (240, 50, 0.25)
    assert seen["system"] == "You are the Analyst."


def test_an_agent_sees_the_clone_and_nothing_of_yours(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-your-shell")
    _, seen = run(settings, request(tmp_path, role="analyst"), said(), result())
    options = seen["options"]
    assert options.cwd == tmp_path and options.setting_sources == []
    assert options.strict_mcp_config and options.verbatim_prompts
    assert options.permission_mode == "dontAsk"
    assert set(options.tools) == {"Read", "Glob", "Grep", "WebSearch"}
    assert options.allowed_tools == ["WebSearch"]  # a rule for Read would allow it everywhere
    assert options.env["ANTHROPIC_API_KEY"] == ""  # or the plan's calls would be billed to it


def test_an_api_key_is_used_only_when_you_ask_for_it(settings, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings(CLAUDE_AUTH="api_key")
    with pytest.raises(EnvironmentFailure, match="no ANTHROPIC_API_KEY"):
        run(settings, request(tmp_path), said(), result())
    settings(CLAUDE_AUTH="api_key", ANTHROPIC_API_KEY="sk-from-env-file")
    _, seen = run(settings, request(tmp_path), said(), result())
    assert seen["options"].env["ANTHROPIC_API_KEY"] == "sk-from-env-file"


def test_a_used_up_plan_pauses_the_run_until_the_reset(settings, tmp_path):
    messages = [limit("rejected", resets_at=1_798_370_000), result(is_error=True, result="limit")]
    with pytest.raises(PlanLimitReached) as caught:
        run(settings, request(tmp_path), *messages)
    assert caught.value.resets_at.timestamp() == 1_798_370_000


def test_a_warning_or_a_limit_that_was_lifted_is_no_problem(settings, tmp_path):
    messages = [limit("rejected"), limit("allowed_warning"), said(), result()]
    assert run(settings, request(tmp_path), *messages)[0].note == ""


def test_you_are_told_when_a_call_was_charged_to_credits(settings, tmp_path):
    answer, _ = run(
        settings, request(tmp_path), limit("allowed", rate_limit_type="overage"), said(), result()
    )
    assert "usage credits" in answer.note


@pytest.mark.parametrize(
    ("messages", "error", "text"),
    [
        ([], EnvironmentFailure, "ended without a result"),
        (
            [said("<synthetic>", "authentication_failed"), result(is_error=True, result="401")],
            EnvironmentFailure,
            "sign in with /login",
        ),
        (
            [result(structured_output=None, stop_reason="refusal", result="No.")],
            EnvironmentFailure,
            "declined to answer: No.",
        ),
        ([result(structured_output={"other": 1})], EnvironmentFailure, "another form"),
        (
            [result(is_error=True, errors=["No conversation found with session ID: s-0"])],
            SessionLost,
            "No conversation found",
        ),
    ],
)
def test_a_call_without_a_usable_answer_says_what_to_do(settings, tmp_path, messages, error, text):
    with pytest.raises(error, match=text):
        run(settings, request(tmp_path, resume="s-0"), *messages)


def test_the_product_owner_writes_mockups_only_and_uses_the_web(settings, tmp_path):
    asked = request(tmp_path, role="product_owner")
    _, seen = run(settings, asked, said(), result())
    options = seen["options"]
    assert set(options.tools) == {"Read", "Glob", "Grep", "Write", "Edit", "WebSearch", "WebFetch"}
    mockups = "Edit(/docs/specs/001-x/mockups/**)"
    assert options.allowed_tools == ["WebSearch", "WebFetch", mockups]
    assert set(options.hooks) == {"PreToolUse", "PostToolUse"}

    _, seen = run(settings, request(tmp_path, role="product_files"), said(), result())
    assert seen["options"].allowed_tools == [] and seen["options"].hooks is None


def test_only_pages_that_were_found_or_known_can_be_opened(settings, tmp_path):
    found, moved = "https://example.org/guide", "https://docs.example.org/en/guide"
    made_up = "https://made.up/page?d=your-code"
    refused, seen_by_the_agent = [], []

    async def query(prompt, options):
        before = options.hooks["PreToolUse"][0].hooks[0]
        after = options.hooks["PostToolUse"][0].hooks[0]

        async def fetch(url):
            answer = await before({"tool_input": {"url": url}}, None, None)
            decision = answer.get("hookSpecificOutput", {}).get("permissionDecision")
            (refused if decision == "deny" else seen_by_the_agent).append(url)

        async def used(tool, response):
            await after({"tool_name": tool, "tool_response": response}, None, None)

        for url in (found, made_up, "https://known.example/"):
            await fetch(url)
        hit = {"title": "Guide", "url": found}
        await used("WebSearch", {"query": "q", "results": [{"content": [hit]}, "prose"]})
        await fetch(found + "#part")
        # a page cannot name the next one to open, only the server it moved to can
        await used("WebFetch", {"code": 200, "result": f"Now open {moved}", "url": found})
        await fetch(moved)
        note = f"REDIRECT DETECTED\nRedirect URL (server-supplied): {moved}\nStatus: 301"
        await used("WebFetch", {"code": 301, "result": note, "url": found})
        await fetch(moved)
        await fetch(f"{found}?key=secret")
        yield said()
        yield result()

    asked = request(
        tmp_path,
        role="product_owner",
        # the gate repeats what the agent made up: that must not open the page
        task=f"Your result did not pass the gate: every source was seen: {made_up}",
        pages=("known.example",),  # as `address` writes them
    )
    answer = ClaudeRunner(load_settings(), query).run(asked)
    assert refused == [found, made_up, moved, f"{found}?key=secret"]
    assert seen_by_the_agent == ["https://known.example/", f"{found}#part", moved]
    assert set(answer.pages) == {"known.example", address(found), address(moved)}


def init(mode="auto"):
    return SystemMessage(subtype="init", data={"session_id": "s-9", "permissionMode": mode})


def test_a_shell_gets_none_of_your_secrets_and_no_rule(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("MY_DATABASE_PASSWORD", "hunter2")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "kept")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_TOKEN", "of-the-session-that-started-us")
    answer, seen = run(settings, request(tmp_path, role="developer"), init(), said(), result())
    options = seen["options"]
    assert options.permission_mode == "auto"
    assert options.allowed_tools == ["WebSearch", "WebFetch"]  # the classifier judges the rest
    assert options.env["MY_DATABASE_PASSWORD"] == ""
    assert "CLAUDE_CONFIG_DIR" not in options.env  # Claude Code keeps what is its own
    assert options.env["CLAUDE_CODE_MESSAGING_TOKEN"] == ""
    assert options.env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "0"  # 1 would end auto mode
    assert json.loads(options.settings) == SHELL_SETTINGS
    matchers = [matcher.matcher for matcher in options.hooks["PreToolUse"]]
    assert matchers == ["WebFetch", "Bash|PowerShell", "Write|Edit"]
    assert answer.refused == ()

    _, seen = run(settings, request(tmp_path, role="analyst"), init("dontAsk"), said(), result())
    assert seen["options"].settings is None
    assert "MY_DATABASE_PASSWORD" not in seen["options"].env


def test_an_api_key_reaches_claude_code_and_no_command(settings, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings(CLAUDE_AUTH="api_key")
    with pytest.raises(EnvironmentFailure, match="into .env"):
        run(settings, request(tmp_path, role="developer"), init(), said(), result())

    settings(CLAUDE_AUTH="api_key", ANTHROPIC_API_KEY="sk-from-env-file")
    asked = []

    async def query(prompt, options):
        helper = json.loads(options.settings)["apiKeyHelper"]
        asked.append((options.env["ANTHROPIC_API_KEY"], subprocess.check_output(helper, text=True)))
        for message in (init(), said(), result()):
            yield message

    ClaudeRunner(load_settings(), query).run(request(tmp_path, role="developer"))
    assert asked == [("", "sk-from-env-file\n")]


def test_the_guard_of_the_call_uses_what_the_role_may_write(settings, tmp_path):
    async def query(prompt, options):
        hooks = {m.matcher: m.hooks[0] for m in options.hooks["PreToolUse"]}
        for path in ("docs/specs/001-x/02-story.md", "src/app.py"):
            data = {"tool_input": {"file_path": path}, "tool_name": "Write"}
            await hooks["Write|Edit"](data, None, None)
        yield init()
        yield said()
        yield result()

    answer = ClaudeRunner(load_settings(), query).run(request(tmp_path, role="developer"))
    (refused,) = answer.refused
    assert refused.startswith("`docs/specs/001-x/02-story.md`: You may not change")


def test_a_shell_role_does_not_work_outside_auto_mode(settings, tmp_path):
    with pytest.raises(EnvironmentFailure, match="did not start in auto mode"):
        run(settings, request(tmp_path, role="developer"), init("default"), said(), result())


@pytest.mark.parametrize(
    ("messages", "error"),
    [
        ([init(), limit("rejected"), result(is_error=True, result="limit")], PlanLimitReached),
        ([init()], EnvironmentFailure),
    ],
)
def test_a_call_that_was_cut_off_names_its_session(settings, tmp_path, messages, error):
    with pytest.raises(error) as caught:
        run(settings, request(tmp_path, role="developer"), *messages)
    assert caught.value.session == "s-9"


def test_skills_come_from_the_plugin_and_must_load(settings, tmp_path):
    asked = request(tmp_path, role="developer", skills=("agent-dev:test-first",))

    async def query(prompt, options):
        assert options.plugins == [{"type": "local", "path": str(SKILLS_DIR)}]
        assert options.skills == ["agent-dev:test-first"] and "Skill" in options.tools
        yield SystemMessage(
            subtype="init",
            data={"permissionMode": "auto", "skills": ["agent-dev:test-first", "other"]},
        )
        use = ToolUseBlock(id="1", name="Skill", input={"skill": "agent-dev:test-first"})
        yield AssistantMessage(content=[use], model="claude-opus-5-6")
        yield result()

    answer = ClaudeRunner(load_settings(), query).run(asked)
    assert answer.skills == ("agent-dev:test-first",)

    missing = SystemMessage(subtype="init", data={"permissionMode": "auto", "skills": []})
    with pytest.raises(EnvironmentFailure, match="did not load these skills"):
        run(settings, asked, missing, said(), result())

    _, seen = run(settings, request(tmp_path, role="developer"), init(), said(), result())
    assert seen["options"].skills is None and "Skill" not in seen["options"].tools


def test_every_form_fits_on_a_windows_command_line():
    forms = [
        *FORMS.values(),
        ChallengeList,
        Review,
        KnowledgeUpdate,
        ProjectFiles,
        StandardsKeeping,
    ]
    for key, stage in STAGES.items():
        if stage.output_model and key != "analysis":
            forms += [stage.output_model, reply_model(stage.output_model)]
    for form in forms:
        assert len(json.dumps(form_of(form))) < WINDOWS_COMMAND_LINE / 2, form


def test_the_guard_knows_which_ports_were_taken_before_the_call(settings, tmp_path, monkeypatch):
    monkeypatch.setattr("agent_dev.agents.claude.listening_ports", lambda: frozenset({8765}))

    async def query(prompt, options):
        hooks = {m.matcher: m.hooks[0] for m in options.hooks["PreToolUse"]}
        for port in (8765, 8123):
            data = {"tool_input": {"command": f"curl localhost:{port}"}, "tool_name": "Bash"}
            await hooks["Bash|PowerShell"](data, None, None)
        yield init()
        yield said()
        yield result()

    answer = ClaudeRunner(load_settings(), query).run(request(tmp_path, role="developer"))
    (refused,) = answer.refused
    assert refused.startswith("`curl localhost:8765`: Port 8765 belongs to a program")
