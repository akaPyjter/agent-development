"""Real agents: the Claude Agent SDK on the Claude Code that is installed on this computer.

An agent sees the clone and its task, nothing else of yours: no personal settings, memory, hooks,
skills, MCP servers or claude.ai connectors. One with a shell also gets none of your environment
variables beyond what a command of the target repository gets, and `agents/guard.py` sees each of
its commands first.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agent_dev.agents.guard import Guard
from agent_dev.agents.pages import Pages
from agent_dev.agents.roles import SHELL
from agent_dev.agents.runner import AgentRequest, AgentResult, form_of
from agent_dev.config import Settings, api_key, env_file
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached, SessionLost
from agent_dev.paths import SKILLS_DIR
from agent_dev.target.commands import child_env, listening_ports
from agent_dev.target.profile import Profile

# Reading works inside the clone without a permission rule, and is refused outside it. A rule such
# as "Read" would allow reading anywhere, so the runner never adds one for them. Writing gets a rule
# for the folders a role may write, and no other.
FILE_TOOLS = {"Read", "Glob", "Grep", "Write", "Edit"}
MAX_MESSAGE_BYTES = 32 * 1024 * 1024  # a picture that an agent reads arrives as one message
UNKNOWN_RESET = timedelta(minutes=30)

ENVIRONMENT = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    "CLAUDE_CODE_EFFORT_LEVEL": "",  # it would win over the effort from the settings
    # an unavailable model must stop the run, not be replaced by another one unseen
    "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1",
    "ANTHROPIC_AUTH_TOKEN": "",
}

# for a role with a shell
SHELL_ENVIRONMENT = {
    # 1 would force the default permission mode, and auto mode is a part of the fence
    "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "0",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1",
    "BASH_DEFAULT_TIMEOUT_MS": "300000",  # a test suite takes longer than a listing
    "BASH_MAX_TIMEOUT_MS": "1200000",
    "DISABLE_AUTOUPDATER": "1",  # the fence was tried on the version that is installed
    "PYTHONIOENCODING": "utf-8",
}
# the file tools read and write nothing outside the folder the agent works in
SHELL_SETTINGS = {
    "permissions": {
        "blockReadsOutsideWorkingDirectories": True,
        "blockWritesOutsideWorkingDirectories": True,
        "deny": ["Bash(git push *)", "PowerShell(git push *)"],
    }
}
# beyond what a command of the target repository gets: Claude Code's own, and what a shell needs
_KEPT_PREFIXES = ("ANTHROPIC_", "CLAUDE_")
_KEPT = frozenset("PSMODULEPATH COMMONPROGRAMW6432 MSYSTEM EXEPATH TERM".split())
# but not what belongs to a Claude Code session this program was started in, such as its
# message token
_OF_A_SESSION = (
    "CLAUDE_CODE_SESSION",
    "CLAUDE_CODE_CHILD",
    "CLAUDE_CODE_MESSAGING",
    "CLAUDE_CODE_SSE",
    "CLAUDE_PID",
    "CLAUDE_EFFORT",
)


def shell_environment() -> dict[str, str]:
    """As little of your environment as a command of the target repository gets.

    The SDK adds its values to your variables, so what must not pass is emptied, not left out.
    """
    passed = child_env()
    hidden = {
        key: ""
        for key in os.environ
        if key.upper().startswith(_OF_A_SESSION)
        or (
            key not in passed
            and key.upper() not in _KEPT
            and not key.upper().startswith(_KEPT_PREFIXES)
        )
    }
    path = {key: value for key, value in passed.items() if key.upper() == "PATH"}
    windows = {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"} if os.name == "nt" else {}
    return hidden | path | SHELL_ENVIRONMENT | windows


@dataclass
class _Heard:
    """What a finished call left behind."""

    result: Any = None  # the ResultMessage
    model: str = ""
    error: str = ""  # kind of the last API error
    limit: Any = None  # the RateLimitInfo that refused the call
    on_credits: bool = False
    failure: Exception | None = None
    stderr: deque[str] = field(default_factory=lambda: deque(maxlen=20))
    pages: Pages | None = None  # for a role that uses the web
    guard: Guard | None = None  # for a role with a shell
    session: str = ""  # also of a call that was cut off
    mode: str = ""  # the permission mode that Claude Code started in
    key_helper: str = ""  # a command that gives the API key to Claude Code alone
    skills: list[str] = field(default_factory=list)  # the ones that were read
    missing: list[str] = field(default_factory=list)  # skills that Claude Code did not load


class ClaudeRunner:
    def __init__(
        self,
        settings: Settings,
        query: Callable[..., Any] | None = None,
        guard: Guard | None = None,
    ) -> None:
        self.settings = settings
        self.query = query  # tests pass their own
        self.guard = guard  # the try of the fence passes one that records

    def run(self, request: AgentRequest) -> AgentResult:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            # in a file, because Windows limits the length of a command line
            prompt = Path(folder) / "system-prompt.md"
            prompt.write_text(request.system_prompt, encoding="utf-8")
            heard = _Heard()
            if "WebFetch" in request.role.tools:
                heard.pages = Pages(request.pages)
            if request.role.has_shell:
                heard.guard = self.guard or Guard(
                    request.cwd,
                    _writable(request),
                    planning=request.part == "plan",
                    taken=listening_ports(),
                )
                if not self.settings.uses_plan:
                    heard.key_helper = _key_helper(Path(folder))
            try:
                asyncio.run(self._listen(request, self._options(request, prompt, heard), heard))
                return _read(request, heard)
            except TimeoutError as error:
                minutes = request.timeout_seconds // 60
                failure = EnvironmentFailure(
                    f"The {request.role.title} did not finish within {minutes} minutes "
                    "(AGENT_TIMEOUT_MINUTES)"
                )
                failure.session = heard.session
                raise failure from error
            except SessionLost:
                raise
            except (EnvironmentFailure, PlanLimitReached) as error:
                error.session = heard.session  # the next call can go on where this one stopped
                raise

    def _options(self, request: AgentRequest, prompt: Path, heard: _Heard) -> Any:
        from claude_agent_sdk import ClaudeAgentOptions

        tools = [*request.role.tools, *(["Skill"] if request.skills else [])]
        shell = request.role.has_shell
        # no rule for the shell: auto mode judges each command, after the guard. The SDK adds a
        # rule for each skill
        allowed = [t for t in tools if t not in FILE_TOOLS and t not in SHELL and t != "Skill"]
        env = ENVIRONMENT | {"ANTHROPIC_API_KEY": "" if heard.key_helper else self._key()}
        fenced = dict(SHELL_SETTINGS)
        if heard.key_helper:
            fenced["apiKeyHelper"] = heard.key_helper
        if request.role.permission_mode == "dontAsk":
            # "Edit" rules hold for Write too. One slash: a path inside the working directory
            folders = (glob.replace("{spec}", request.spec_dir) for glob in request.role.writes)
            allowed += [f"Edit(/{folder})" for folder in folders]
        return ClaudeAgentOptions(
            model=request.model,
            effort=request.effort,
            cwd=request.cwd,
            cli_path=claude_code(),
            system_prompt={"type": "file", "path": str(prompt)},
            tools=tools,
            allowed_tools=allowed,
            permission_mode=request.role.permission_mode,
            hooks=_hooks(heard),
            settings=json.dumps(fenced) if shell else None,
            output_format={"type": "json_schema", "schema": form_of(request.output_model)},
            resume=request.resume,
            setting_sources=[],
            plugins=[{"type": "local", "path": str(SKILLS_DIR)}] if request.skills else [],
            skills=list(request.skills) if request.skills else None,
            strict_mcp_config=True,
            verbatim_prompts=True,  # `@path` or `/command` in your description stay plain text
            env=shell_environment() | env if shell else env,
            max_buffer_size=MAX_MESSAGE_BYTES,
            stderr=heard.stderr.append,
        )

    def _key(self) -> str:
        """Empty for a claude.ai login: Claude Code would prefer a key, and bill the API."""
        if self.settings.uses_plan:
            return ""
        if key := api_key() or os.environ.get("ANTHROPIC_API_KEY", ""):
            return key
        raise EnvironmentFailure("CLAUDE_AUTH is api_key, but .env has no ANTHROPIC_API_KEY")

    async def _listen(self, request: AgentRequest, options: Any, heard: _Heard) -> None:
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeSDKError,
            RateLimitEvent,
            ResultMessage,
            SystemMessage,
            ToolUseBlock,
            query,
        )

        try:
            async with asyncio.timeout(request.timeout_seconds):
                stream = (self.query or query)(prompt=request.task, options=options)
                async for message in stream:
                    if isinstance(message, ResultMessage):
                        heard.result = message
                    elif isinstance(message, SystemMessage) and message.subtype == "init":
                        heard.session = message.data.get("session_id") or heard.session
                        heard.mode = message.data.get("permissionMode") or ""
                        listed = message.data.get("skills")
                        if listed is not None:
                            heard.missing = sorted(set(request.skills) - set(listed))
                        if _wrong_mode(request, heard) or heard.missing:
                            break  # the call could not do its work as agreed
                    elif isinstance(message, AssistantMessage):
                        heard.error = message.error or ""
                        heard.session = message.session_id or heard.session
                        heard.skills += [
                            str(block.input.get("skill", ""))
                            for block in message.content
                            if isinstance(block, ToolUseBlock) and block.name == "Skill"
                        ]
                        if not message.model.startswith("<"):  # "<synthetic>" reports an error
                            heard.model = message.model
                    elif isinstance(message, RateLimitEvent):
                        info = message.rate_limit_info
                        heard.limit = info if info.status == "rejected" else None
                        overage = info.rate_limit_type == "overage" or info.raw.get(
                            "isUsingOverage"
                        )
                        heard.on_credits |= bool(overage)
                await stream.aclose()
        except ClaudeSDKError as error:  # also raised after an error result, which says more
            heard.failure = error


def _writable(request: AgentRequest) -> Callable[[str], bool]:
    profile = request.profile or Profile()
    return lambda path: request.role.may_write(path, request.spec_dir, profile)


def _hooks(heard: _Heard) -> dict[str, list[Any]] | None:
    found: dict[str, list[Any]] = {}
    for watcher in (heard.pages, heard.guard):
        for event, matchers in (watcher.hooks() if watcher else {}).items():
            found.setdefault(event, []).extend(matchers)
    return found or None


def _wrong_mode(request: AgentRequest, heard: _Heard) -> bool:
    return request.role.permission_mode == "auto" and heard.mode not in ("", "auto")


def _key_helper(folder: Path) -> str:
    """The command that Claude Code asks for the API key, so that the key is in the environment
    of no command of an agent."""
    if not api_key():
        raise EnvironmentFailure(
            "Put ANTHROPIC_API_KEY into .env: from your environment, the commands of a role with "
            "a shell would see it"
        )
    script = folder / "api-key.py"
    script.write_text(
        "from dotenv import dotenv_values\n"
        f"values = dotenv_values({str(env_file())!r}, interpolate=False)\n"
        "print(values['ANTHROPIC_API_KEY'].strip())\n",
        encoding="utf-8",
    )
    return f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"'


def claude_code() -> str:
    # `claude.cmd` of an npm install cannot take the arguments the SDK passes
    if path := shutil.which("claude.exe" if os.name == "nt" else "claude"):
        return path
    raise EnvironmentFailure(
        "Claude Code is not installed, or not on the PATH: https://code.claude.com/docs/en/setup"
    )


def _read(request: AgentRequest, heard: _Heard) -> AgentResult:
    if _wrong_mode(request, heard):
        raise EnvironmentFailure(
            f"Claude Code did not start in auto mode with {request.model} (it started in "
            f"{heard.mode} mode), so no command would run. Pick a model that supports auto mode."
        )
    if heard.missing:
        raise EnvironmentFailure(f"Claude Code did not load these skills: {heard.missing}")
    result = heard.result
    if result is None or result.is_error or result.structured_output is None:
        raise _problem(request, heard)
    try:
        output = request.output_model.model_validate(result.structured_output)
    except ValidationError as error:
        raise EnvironmentFailure(
            f"The {request.role.title} answered in another form than agreed: {error}"
        ) from error
    usage = result.usage or {}
    tokens_in = sum(
        usage.get(key) or 0
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    )
    return AgentResult(
        output,
        session_id=result.session_id,
        model=heard.model,
        tokens_in=tokens_in,
        tokens_out=usage.get("output_tokens") or 0,
        cost_usd=result.total_cost_usd or 0.0,
        note="This call was charged to your usage credits" if heard.on_credits else "",
        pages=tuple(sorted(heard.pages.seen)) if heard.pages else (),
        refused=tuple(heard.guard.refused) if heard.guard else (),
        skills=tuple(dict.fromkeys(s for s in heard.skills if s in request.skills)),
    )


def _problem(request: AgentRequest, heard: _Heard) -> Exception:
    """The exception that says what to do about a call without a usable answer."""
    if heard.limit:
        now = datetime.now().astimezone()
        reset = heard.limit.resets_at
        return PlanLimitReached(
            datetime.fromtimestamp(reset).astimezone() if reset else now + UNKNOWN_RESET
        )
    result, who = heard.result, f"The {request.role.title}"
    text = str(heard.failure or "it ended without a result")
    if result is not None:
        text = result.result or "; ".join(result.errors or []) or result.subtype
    if request.resume and "No conversation found" in text:
        return SessionLost(text)
    if heard.error == "authentication_failed":
        return EnvironmentFailure(
            f"Claude Code is not signed in: {text}\nRun `claude`, sign in with /login, try again."
        )
    if result is not None and result.stop_reason == "refusal":
        return EnvironmentFailure(f"{who} ({request.model}) declined to answer: {text}")
    if result is not None and result.subtype == "error_max_structured_output_retries":
        return EnvironmentFailure(f"{who} ({request.model}) gave no answer in the agreed form")
    details = "\n".join(heard.stderr) if result is None else ""
    return EnvironmentFailure(f"Claude Code ({request.model}): {text}\n{details}".strip())
