"""A second connection to agents: OpenAI's Codex CLI, for roles that only read.

A model of another vendor sees other mistakes, and its calls do not count against the Claude plan.
It runs on your ChatGPT sign-in, without your Codex settings, plugins, connectors or memory. The
commands it runs are held in a sandbox that reads the run's clone and nothing else of yours, writes
nothing and has no network. That sandbox is tried before every call: if a file outside the clone can
be read, nothing is sent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agent_dev.agents.roles import READ
from agent_dev.agents.runner import AgentRequest, AgentResult, form_of
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached
from agent_dev.target.commands import child_env, kill_tree

UNKNOWN_RESET = timedelta(minutes=30)
FENCE_SECONDS = 120

PROFILE_NAME = "agent-dev-fence"
# The working folder and what a command needs to start. Nothing else is granted: no writing, no
# network. The same profile holds for the try and for the call.
_FILESYSTEM = '{":minimal"="read",":workspace_roots"={"."="read"}}'
PROFILE = f"permissions.{PROFILE_NAME}={{filesystem={_FILESYSTEM}}}"
# of Windows' two sandboxes only this one can narrow what is read
WINDOWS = ("-c", 'windows.sandbox="mxc"') if os.name == "nt" else ()
SHOW = ("cmd.exe", "/d", "/c", "type") if os.name == "nt" else ("cat",)
# what reaches beyond the clone, and what nobody needs here
OFF = (
    "apps",
    "browser_use",
    "computer_use",
    "hooks",
    "image_generation",
    "in_app_browser",
    "multi_agent",
    "plugins",
    "skill_mcp_dependency_install",
    "view_image",
)
_RESET = re.compile(
    r"[Tt]ry again at (?:([A-Z][a-z]{2} \d{1,2})(?:st|nd|rd|th), (\d{4}) )?(\d{1,2}:\d{2} [AP]M)"
)
_SIGNED_OUT = re.compile(r"\b401\b|unauthorized|not logged in|codex login|sign in again", re.I)


@dataclass(frozen=True)
class Done:
    """A finished process."""

    code: int | None  # None when the time limit was hit
    out: str
    err: str


# runs a command in a folder, for at most so many seconds, with a file as its input
Execute = Callable[[Sequence[str], Path, int, Path | None], Done]


class CodexRunner:
    def __init__(self, execute: Execute | None = None, codex: Sequence[str] = ()) -> None:
        self.execute = execute or _execute  # tests pass their own, and a `codex` that is not there
        self.codex = tuple(codex)

    def run(self, request: AgentRequest) -> AgentResult:
        if not set(request.role.tools) <= set(READ):
            raise EnvironmentFailure(
                f"The {request.role.title} writes files or uses the web, so it cannot run on "
                f"{request.model}. Pick a Claude model in Settings."
            )
        codex = self.codex or _codex()
        self._try_fence(codex, request.cwd)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            prompt = Path(folder, "prompt.md")
            form = Path(folder, "form.json")
            answer = Path(folder, "answer.json")
            text = f"{request.system_prompt}\n\n---\n\n{request.task}\n"
            prompt.write_text(text, encoding="utf-8")
            schema = strict(form_of(request.output_model))
            form.write_text(json.dumps(schema), encoding="utf-8")
            command = [*codex, "exec", "--json", "--color", "never", "--ephemeral"]
            command += ["--ignore-user-config", "--ignore-rules", "--web-search", "disabled"]
            command += ["--no-subagents", "--no-read-memories"]
            for feature in OFF:
                command += ["--disable", feature]
            command += ["-c", PROFILE, "-c", f'default_permissions="{PROFILE_NAME}"', *WINDOWS]
            # no escalation out of the sandbox, and an AGENTS.md is a file to read, not an order
            command += ["-c", 'approval_policy="never"', "-c", "project_doc_max_bytes=0"]
            command += ["--cd", str(request.cwd), "--model", request.model]
            command += ["--effort", request.effort, "--output-schema", str(form)]
            command += ["--output-last-message", str(answer), "-"]
            done = self.execute(command, request.cwd, request.timeout_seconds, prompt)
            if done.code is None:
                minutes = request.timeout_seconds // 60
                raise EnvironmentFailure(
                    f"The {request.role.title} did not finish within {minutes} minutes "
                    "(AGENT_TIMEOUT_MINUTES)"
                )
            return _read(request, done, answer)

    def _try_fence(self, codex: Sequence[str], clone: Path) -> None:
        """A command in the sandbox must read the clone, and nothing beside it."""
        inside = clone / ".git" / "HEAD"  # every clone has it
        with tempfile.TemporaryDirectory(dir=clone.parent, ignore_cleanup_errors=True) as folder:
            outside = Path(folder, "outside.txt")
            word = uuid.uuid4().hex
            outside.write_text(word, encoding="ascii")
            command = [*codex, "sandbox", "-c", PROFILE, *WINDOWS, "-P", PROFILE_NAME]
            command += ["--cd", str(clone), "--", *SHOW, str(inside), str(outside)]
            done = self.execute(command, clone, FENCE_SECONDS, None)
        said = done.out + done.err
        if word in said:
            problem = "a command in it could read a file outside the clone"
        elif inside.read_text(encoding="utf-8").strip() not in said:
            problem = f"it did not start or could not read the clone: {said.strip()[-600:]}"
        else:
            return
        hint = ""
        if os.name == "nt":
            hint = " It needs the MXC sandbox of Windows 11 (build 26100.9278 or later)."
        raise EnvironmentFailure(
            f"The sandbox of Codex does not hold here, so nothing was sent to it: {problem}.{hint} "
            "Or pick a Claude model for this job in Settings."
        )


def strict(schema: dict[str, Any]) -> dict[str, Any]:
    """The form as OpenAI's structured output takes it: every property required, nothing extra."""
    definitions = schema.get("$defs", {})

    def node(value: Any) -> Any:
        if isinstance(value, list):
            return [node(item) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value and len(value) > 1:  # no keyword may stand beside a reference
            target = definitions[value["$ref"].rsplit("/", 1)[-1]]
            value = {**target, **{key: item for key, item in value.items() if key != "$ref"}}
        kept = {}
        for key, item in value.items():
            if key in ("properties", "$defs"):  # their keys are names, not keywords
                kept[key] = {name: node(sub) for name, sub in item.items()}
            elif key != "default":
                kept[key] = node(item)
        if "properties" in kept:
            kept["required"] = list(kept["properties"])
            kept["additionalProperties"] = False
        return kept

    return node(schema)


def _codex() -> tuple[str, ...]:
    if found := shutil.which("codex.exe" if os.name == "nt" else "codex"):
        return (found,)
    # `codex.cmd` of an npm install would pass the arguments through cmd.exe, so run its script
    if os.name == "nt" and (shim := shutil.which("codex.cmd")):
        script = Path(shim).parent / "node_modules/@openai/codex/bin/codex.js"
        if script.is_file() and (node := shutil.which("node")):
            return (node, str(script))
    raise EnvironmentFailure(
        "Codex CLI is not installed, or not on the PATH: https://developers.openai.com/codex/cli\n"
        "Install it and run `codex login`, or pick a Claude model in Settings."
    )


def _env() -> dict[str, str]:
    """No key and no token of yours reaches Codex: it uses your ChatGPT sign-in, or nothing."""
    home = os.environ.get("CODEX_HOME")
    return child_env({"CODEX_HOME": home} if home else None)


def _execute(command: Sequence[str], cwd: Path, seconds: int, stdin: Path | None) -> Done:
    # output goes to files, so that a stray child cannot hang us on a pipe
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        out, err = Path(folder, "out"), Path(folder, "err")
        with (
            out.open("wb") as to_out,
            err.open("wb") as to_err,
            open(stdin or os.devnull, "rb") as source,
        ):
            process = subprocess.Popen(
                command, cwd=cwd, env=_env(), stdin=source, stdout=to_out, stderr=to_err
            )
            try:
                code: int | None = process.wait(seconds)
            except subprocess.TimeoutExpired:
                code = None
            finally:
                kill_tree(process)
        said = [path.read_bytes().decode("utf-8", errors="replace") for path in (out, err)]
    return Done(code, *said)


def _events(output: str) -> list[dict[str, Any]]:
    events = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _read(request: AgentRequest, done: Done, answer: Path) -> AgentResult:
    events = _events(done.out)
    usage = next(
        (e.get("usage") for e in reversed(events) if e.get("type") == "turn.completed"), {}
    )
    if done.code != 0 or not answer.is_file():
        raise _problem(request, done, events)
    try:
        output = request.output_model.model_validate_json(answer.read_bytes())
    except ValidationError as error:
        raise EnvironmentFailure(
            f"The {request.role.title} answered in another form than agreed: {error}"
        ) from error
    return AgentResult(
        output,
        tokens_in=(usage or {}).get("input_tokens") or 0,
        tokens_out=(usage or {}).get("output_tokens") or 0,
    )


def _problem(request: AgentRequest, done: Done, events: list[dict[str, Any]]) -> Exception:
    """The exception that says what to do about a call without a usable answer."""
    said = []
    for event in events:
        if event.get("type") == "turn.failed":
            said.append(str((event.get("error") or {}).get("message", "")))
        elif event.get("type") == "error":
            said.append(str(event.get("message", "")))
    text = "\n".join(filter(None, said)) or done.err.strip() or "it ended without an answer"
    if "usage limit" in text.lower():
        return PlanLimitReached(_reset_time(text), "ChatGPT plan")
    if _SIGNED_OUT.search(text):
        return EnvironmentFailure(
            f"Codex is not signed in: {text[-600:]}\nRun `codex login`, then try again."
        )
    return EnvironmentFailure(f"Codex ({request.model}): {text[-1500:]}")


def _reset_time(text: str) -> datetime:
    """Codex names the local time: "3:05 PM", or with a date "Jan 2nd, 2027 3:05 PM"."""
    now = datetime.now()
    if not (found := _RESET.search(text)):
        return (now + UNKNOWN_RESET).astimezone()
    day, year, clock = found.groups()
    if day:
        when = datetime.strptime(f"{day} {year} {clock}", "%b %d %Y %I:%M %p")
    else:
        time = datetime.strptime(clock, "%I:%M %p")
        when = now.replace(hour=time.hour, minute=time.minute, second=0, microsecond=0)
    return when.astimezone()
