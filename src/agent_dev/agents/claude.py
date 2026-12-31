"""Real agents: the Claude Agent SDK on the Claude Code that is installed on this computer.

An agent sees the clone and its task, nothing else of yours: no personal settings, memory, hooks,
skills, MCP servers or claude.ai connectors.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agent_dev.agents.pages import Pages
from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.config import Settings, api_key
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached, SessionLost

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


class ClaudeRunner:
    def __init__(self, settings: Settings, query: Callable[..., Any] | None = None) -> None:
        self.settings = settings
        self.query = query  # tests pass their own

    def run(self, request: AgentRequest) -> AgentResult:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            # in a file, because Windows limits the length of a command line
            prompt = Path(folder) / "system-prompt.md"
            prompt.write_text(request.system_prompt, encoding="utf-8")
            heard = _Heard()
            if "WebFetch" in request.role.tools:
                heard.pages = Pages(request.pages)
            try:
                asyncio.run(self._listen(request, self._options(request, prompt, heard), heard))
            except TimeoutError as error:
                minutes = request.timeout_seconds // 60
                raise EnvironmentFailure(
                    f"The {request.role.title} did not finish within {minutes} minutes "
                    "(AGENT_TIMEOUT_MINUTES)"
                ) from error
        return _read(request, heard)

    def _options(self, request: AgentRequest, prompt: Path, heard: _Heard) -> Any:
        from claude_agent_sdk import ClaudeAgentOptions

        tools = list(request.role.tools)
        allowed = [tool for tool in tools if tool not in FILE_TOOLS]
        if request.role.permission_mode == "dontAsk":
            # "Edit" rules hold for Write too. One slash: a path inside the working directory
            folders = (glob.replace("{spec}", request.spec_dir) for glob in request.role.writes)
            allowed += [f"Edit(/{folder})" for folder in folders]
        return ClaudeAgentOptions(
            model=request.model,
            effort=request.effort,
            cwd=request.cwd,
            cli_path=_claude_code(),
            system_prompt={"type": "file", "path": str(prompt)},
            tools=tools,
            allowed_tools=allowed,
            permission_mode=request.role.permission_mode,
            hooks=heard.pages.hooks() if heard.pages else None,
            output_format={
                "type": "json_schema",
                "schema": request.output_model.model_json_schema(),
            },
            resume=request.resume,
            setting_sources=[],
            strict_mcp_config=True,
            verbatim_prompts=True,  # `@path` or `/command` in your description stay plain text
            env=ENVIRONMENT | {"ANTHROPIC_API_KEY": self._key()},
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
            query,
        )

        try:
            async with asyncio.timeout(request.timeout_seconds):
                async for message in (self.query or query)(prompt=request.task, options=options):
                    if isinstance(message, ResultMessage):
                        heard.result = message
                    elif isinstance(message, AssistantMessage):
                        heard.error = message.error or ""
                        if not message.model.startswith("<"):  # "<synthetic>" reports an error
                            heard.model = message.model
                    elif isinstance(message, RateLimitEvent):
                        info = message.rate_limit_info
                        heard.limit = info if info.status == "rejected" else None
                        overage = info.rate_limit_type == "overage" or info.raw.get(
                            "isUsingOverage"
                        )
                        heard.on_credits |= bool(overage)
        except ClaudeSDKError as error:  # also raised after an error result, which says more
            heard.failure = error


def _claude_code() -> str:
    # `claude.cmd` of an npm install cannot take the arguments the SDK passes
    if path := shutil.which("claude.exe" if os.name == "nt" else "claude"):
        return path
    raise EnvironmentFailure(
        "Claude Code is not installed, or not on the PATH: https://code.claude.com/docs/en/setup"
    )


def _read(request: AgentRequest, heard: _Heard) -> AgentResult:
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
