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
AUTH_MODES = ("plan", "api_key")
SUGGESTED_MODELS = (
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-haiku-5-5",
    "claude-fable-5-2",
)
JOBS = ("ANALYST", "PRODUCT_OWNER", "ARCHITECT", "DEVELOPER", "QA")
REVIEWERS = ("STORY_REVIEWER", "DESIGN_REVIEWER", "CODE_REVIEWER")


@dataclass(frozen=True)
class Field:
    key: str
    default: str
    kind: str  # model | effort | mode | auth | int | path
    minimum: int = 0
    maximum: int = 0
    help: str = ""


def _fields() -> tuple[Field, ...]:
    fields: list[Field] = []
    for job in JOBS + REVIEWERS:
        fields.append(Field(f"{job}_MODEL", "claude-opus-5-6", "model"))
        fields.append(Field(f"{job}_EFFORT", "medium", "effort"))
        if job in REVIEWERS:
            fields.append(Field(f"{job}_MODE", "advisory", "mode"))
    fields += [
        Field(
            "CLAUDE_AUTH",
            "plan",
            "auth",
            help="plan = claude.ai login, api_key = ANTHROPIC_API_KEY",
        ),
        Field("MAX_AGENT_CALLS", "20", "int", 1, 500, "Calls per run before asking you"),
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


def validate(key: str, value: str) -> str | None:
    """Return an error message, or None when the value is usable."""
    field = FIELDS_BY_KEY[key]
    if any(char in value for char in "\r\n#\"'"):
        return f"{key}: line breaks, quotes and # are not allowed"
    if field.kind == "model" and not re.fullmatch(r"[A-Za-z0-9._\-\[\]:]+", value):
        return f"{key}: not a model ID: {value!r}"
    choices = {"effort": EFFORTS, "mode": REVIEW_MODES, "auth": AUTH_MODES}.get(field.kind)
    if choices and value not in choices:
        return f"{key}: use one of {', '.join(choices)}"
    if field.kind == "int":
        if not value.isdigit() or not field.minimum <= int(value) <= field.maximum:
            return f"{key}: use a whole number from {field.minimum} to {field.maximum}"
    if field.kind == "path" and not value.strip():
        return f"{key}: cannot be empty"
    return None


@dataclass(frozen=True)
class Settings:
    values: dict[str, str]

    def model(self, job: str) -> str:
        return self.values[f"{job}_MODEL"]

    def effort(self, job: str) -> str:
        return self.values[f"{job}_EFFORT"]

    def review_mode(self, reviewer: str) -> str:
        return self.values[f"{reviewer}_MODE"]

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


def load_settings(path: Path | None = None) -> Settings:
    values = read_values(path)
    errors = [error for key, value in values.items() if (error := validate(key, value))]
    if errors:
        raise ConfigError("Invalid settings in .env: " + "; ".join(errors))
    return Settings(values)


def save_settings(updates: dict[str, str], path: Path | None = None) -> list[str]:
    """Write changed values to `.env`. Nothing is written if any value is invalid."""
    path = path or env_file()
    updates = {k: v.strip() for k, v in updates.items() if k in FIELDS_BY_KEY}
    errors = [error for key, value in updates.items() if (error := validate(key, value))]
    if errors:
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
