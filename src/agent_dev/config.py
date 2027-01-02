"""Settings from `.env`. The panel edits the same file and keeps its comments."""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, set_key

from agent_dev.paths import PROJECT_ROOT

EFFORTS = ("low", "medium", "high", "xhigh", "max")
REVIEW_MODES = ("off", "advisory", "blocking")
SWITCH = ("on", "off")
AUTH_MODES = ("plan", "api_key")
SUGGESTED_MODELS = (
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-haiku-5-5",
    "claude-fable-5-2",
    # these run through Codex CLI on your ChatGPT sign-in, and only jobs that just read take them
    "gpt-6.3-astra",
    "gpt-6.2-sol",
    "gpt-6.1-terra",
    "gpt-6-luna",
)


JOB_PARTS = ("MODEL", "MODELS", "EFFORT", "MODE")


@dataclass(frozen=True)
class Job:
    """One kind of agent call. It has its own model and effort, and some have a mode."""

    key: str  # prefix of its settings
    title: str
    model: str = "claude-opus-5-6"
    effort: str = "medium"
    mode: str = ""  # default of its `_MODE` setting; empty when it has none
    modes: tuple[str, ...] = ()
    models: str = ""  # default of its `_MODELS` setting, for a job that uses several in turn
    help: str = ""
    reads_only: bool = False  # its role has no other tools, so a GPT model can take it


JOBS = (
    Job(
        "ANALYST",
        "Analyst: first and last pass",
        effort="high",
        help="The strongest model you want to pay for. claude-fable-5-2 is stronger than Opus, "
        "but on a Pro plan every call to it is charged to your usage credits",
    ),
    Job(
        "ANALYST_CHECK",
        "Analyst: checks in between",
        models="claude-opus-5-6,claude-sonnet-5-6,claude-opus-5-5,claude-haiku-5-5",
        help="Each check takes the next model of this list and skips the one of the first pass",
    ),
    Job(
        "ANALYST_CHALLENGE",
        "Analyst: challenges to the other roles",
        model="claude-sonnet-5-6",
        mode="on",
        modes=SWITCH,
        help="on = the author of each stage has to answer them. Up to two more calls per stage. "
        "Another model than the authors use sees other mistakes. The design has an attacker of "
        "its own",
        reads_only=True,
    ),
    Job(
        "ANALYST_KNOWLEDGE",
        "Analyst: knowledge base during development",
        model="claude-sonnet-5-6",
        reads_only=True,
    ),
    Job("PRODUCT_OWNER", "Product Owner"),
    Job(
        "PRODUCT_OWNER_FILES",
        "Product Owner: project files",
        model="claude-sonnet-5-6",
        help="Keeps PRODUCT.md, DESIGN.md and SPEC.md of the target repository",
        reads_only=True,
    ),
    Job("ARCHITECT", "Architect", effort="high"),
    Job(
        "ARCHITECT_STANDARDS",
        "Architect: code standards",
        model="claude-sonnet-5-6",
        help="Keeps CODE_STANDARDS.md of the target repository, when it is missing or lacks "
        "something",
    ),
    Job("DEVELOPER", "Developer"),
    Job("QA", "QA"),
    Job("STORY_REVIEWER", "Story reviewer", mode="advisory", modes=REVIEW_MODES, reads_only=True),
    Job(
        "DESIGN_ATTACKER",
        "Design attacker",
        model="claude-sonnet-5-6",
        mode="on",
        modes=SWITCH,
        help="Tries to break the design before anyone builds it, and the Architect has to answer. "
        "A gpt-... model runs through Codex CLI on your ChatGPT sign-in: the code of your "
        "repository then also goes to OpenAI",
        reads_only=True,
    ),
    Job("DESIGN_REVIEWER", "Design reviewer", mode="advisory", modes=REVIEW_MODES, reads_only=True),
    Job("CODE_REVIEWER", "Code reviewer", mode="advisory", modes=REVIEW_MODES, reads_only=True),
    Job(
        "FENCE_PROBE",
        "Check of the shell fence",
        model="claude-haiku-5-5",
        effort="low",
        help="Tries to get out of the fence around the shell, once for each version of Claude "
        "Code, before a Developer gets a shell (also: agent-dev doctor)",
    ),
)


@dataclass(frozen=True)
class Field:
    key: str
    default: str
    kind: str  # model | models | effort | mode | auth | int | path
    minimum: int = 0
    maximum: int = 0
    help: str = ""
    choices: tuple[str, ...] = ()


def _fields() -> tuple[Field, ...]:
    fields: list[Field] = []
    for job in JOBS:
        if job.models:
            fields.append(Field(f"{job.key}_MODELS", job.models, "models"))
        else:
            fields.append(Field(f"{job.key}_MODEL", job.model, "model"))
        fields.append(Field(f"{job.key}_EFFORT", job.effort, "effort", choices=EFFORTS))
        if job.mode:
            fields.append(Field(f"{job.key}_MODE", job.mode, "mode", choices=job.modes))
    fields += [
        Field(
            "CLAUDE_AUTH",
            "plan",
            "auth",
            help="plan = claude.ai login, api_key = ANTHROPIC_API_KEY from .env",
            choices=AUTH_MODES,
        ),
        Field("ANALYST_MIN_PASSES", "3", "int", 3, 5, "Draft, checks and final pass together"),
        Field("ANALYST_MAX_PASSES", "5", "int", 3, 5, "The end, even if a check asks for more"),
        Field(
            "DEVELOPER_SKILLS",
            "on",
            "mode",
            help="on = the Developer reads skills of src/agent_dev/skills; off to compare",
            choices=SWITCH,
        ),
        Field("MAX_AGENT_CALLS", "40", "int", 1, 500, "Calls per run before asking you"),
        Field("MAX_GATE_FIXES", "2", "int", 0, 10, "Times an author may fix a rejected result"),
        Field("MAX_DEV_QA_ROUNDS", "3", "int", 1, 20, "Developer-QA rounds before asking you"),
        Field("AGENT_TIMEOUT_MINUTES", "45", "int", 1, 600, "Time limit for one agent call"),
        Field(
            "WORKSPACE_DIR",
            "~/.agent-dev",
            "path",
            help="Runs and clones. Runs in an old folder are not listed",
        ),
        Field("PANEL_PORT", "8321", "int", 1024, 65535, "Used at the next start of the panel"),
    ]
    return tuple(fields)


FIELDS = _fields()
FIELDS_BY_KEY = {field.key: field for field in FIELDS}


class ConfigError(Exception):
    """A setting in `.env` has a value that cannot be used."""


def env_file() -> Path:
    return Path(os.environ.get("AGENT_DEV_ENV_FILE") or PROJECT_ROOT / ".env")


def from_openai(model: str) -> bool:
    """A model that Codex CLI runs, not Claude Code."""
    return model.startswith("gpt-")


def _model_list(value: str) -> list[str]:
    return [model.strip() for model in value.split(",") if model.strip()]


def validate(key: str, value: str) -> str | None:
    """Return an error message, or None when the value is usable."""
    field = FIELDS_BY_KEY[key]
    if any(char in value for char in "\r\n#\"'"):
        return f"{key}: line breaks, quotes and # are not allowed"
    if field.kind in ("model", "models"):
        models = _model_list(value) if field.kind == "models" else [value]
        wrong = [model for model in models if not re.fullmatch(r"[A-Za-z0-9._\-\[\]:]+", model)]
        if wrong or not models:
            return f"{key}: not a model ID: {(wrong or [value])[0]!r}"
    if field.choices and value not in field.choices:
        return f"{key}: use one of {', '.join(field.choices)}"
    if field.kind == "int":
        if not value.isdigit() or not field.minimum <= int(value) <= field.maximum:
            return f"{key}: use a whole number from {field.minimum} to {field.maximum}"
    if field.kind == "path" and not value.strip():
        return f"{key}: cannot be empty"
    return None


def problems(values: dict[str, str]) -> list[str]:
    """Everything wrong with a complete set of settings, also how they fit together."""
    errors = [error for key, value in values.items() if (error := validate(key, value))]
    if errors:
        return errors
    settings = Settings(values)
    minimum, maximum = settings.analyst_passes
    if minimum > maximum:
        errors.append("ANALYST_MIN_PASSES: cannot be more than ANALYST_MAX_PASSES")
    if len(settings.check_models) < (checks := minimum - 2):
        errors.append(
            f"ANALYST_CHECK_MODELS: {minimum} passes need {checks} different model(s) "
            "other than ANALYST_MODEL"
        )
    for job in JOBS:
        key = f"{job.key}_MODELS" if job.models else f"{job.key}_MODEL"
        if not job.reads_only and any(map(from_openai, _model_list(values[key]))):
            errors.append(
                f"{key}: a GPT model can only take a job that just reads, and this writes "
                "files or uses the web"
            )
    return errors


@dataclass(frozen=True)
class Settings:
    values: dict[str, str]

    def model(self, job: str) -> str:
        return self.values[f"{job}_MODEL"]

    def effort(self, job: str) -> str:
        return self.values[f"{job}_EFFORT"]

    def mode(self, job: str) -> str:
        return self.values[f"{job}_MODE"]

    @property
    def check_models(self) -> tuple[str, ...]:
        """Models for the Analyst's checks, in order: each once, never the strongest one."""
        models = _model_list(self.values["ANALYST_CHECK_MODELS"])
        return tuple(m for m in dict.fromkeys(models) if m != self.model("ANALYST"))

    @property
    def analyst_passes(self) -> tuple[int, int]:
        return int(self.values["ANALYST_MIN_PASSES"]), int(self.values["ANALYST_MAX_PASSES"])

    @property
    def uses_plan(self) -> bool:
        return self.values["CLAUDE_AUTH"] == "plan"

    @property
    def max_agent_calls(self) -> int:
        return int(self.values["MAX_AGENT_CALLS"])

    @property
    def max_gate_fixes(self) -> int:
        return int(self.values["MAX_GATE_FIXES"])

    @property
    def max_dev_qa_rounds(self) -> int:
        return int(self.values["MAX_DEV_QA_ROUNDS"])

    @property
    def agent_timeout_seconds(self) -> int:
        return int(self.values["AGENT_TIMEOUT_MINUTES"]) * 60

    @property
    def workspace_dir(self) -> Path:
        return Path(self.values["WORKSPACE_DIR"]).expanduser().resolve()

    @property
    def panel_port(self) -> int:
        return int(self.values["PANEL_PORT"])


def read_values(path: Path | None = None) -> dict[str, str]:
    """Known settings with defaults filled in, not yet validated. Other keys are ignored."""
    path = path or env_file()
    found = dotenv_values(path, interpolate=False) if path.is_file() else {}
    return {f.key: (found.get(f.key) or f.default).strip() for f in FIELDS}


def default_settings() -> Settings:
    return Settings({field.key: field.default for field in FIELDS})


def load_settings(path: Path | None = None) -> Settings:
    values = read_values(path)
    if errors := problems(values):
        raise ConfigError("Invalid settings in .env: " + "; ".join(errors))
    return Settings(values)


def api_key(path: Path | None = None) -> str:
    """The key for CLAUDE_AUTH=api_key. Not a field, so that no page ever shows it."""
    path = path or env_file()
    found = dotenv_values(path, interpolate=False) if path.is_file() else {}
    return (found.get("ANTHROPIC_API_KEY") or "").strip()


def save_settings(updates: dict[str, str], path: Path | None = None) -> list[str]:
    """Write changed values to `.env`. Nothing is written if any value is invalid."""
    path = path or env_file()
    updates = {k: v.strip() for k, v in updates.items() if k in FIELDS_BY_KEY}
    if errors := problems({**read_values(path), **updates}):
        return errors
    if not path.is_file():
        example = PROJECT_ROOT / ".env.example"
        shutil.copyfile(example, path) if example.is_file() else path.touch()
    current = read_values(path)
    uses_crlf = b"\r\n" in path.read_bytes()
    for key, value in updates.items():
        if current[key] != value:
            set_key(path, key, value, quote_mode="never", encoding="utf-8")
    if not uses_crlf:  # python-dotenv writes CRLF on Windows; keep the file as it was
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    return []
