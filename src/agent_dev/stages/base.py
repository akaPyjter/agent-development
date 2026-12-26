"""What every stage has: a role, a gate and a document. Each stage lives in its own folder."""

from __future__ import annotations

import inspect
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel

from agent_dev.agents.roles import ROLES
from agent_dev.core.flow import Outcome
from agent_dev.core.models import DecisionRecord, GateResult, Review, Run
from agent_dev.core.store import Store
from agent_dev.target.profile import Profile
from agent_dev.target.workspace import changed_files, diff

SHARED_TEMPLATES = Path(__file__).parent / "_shared"
MAX_DIFF_CHARS = 60_000
Model = TypeVar("Model", bound=BaseModel)


def _cell(value: object) -> str:
    """Text as one markdown table cell."""
    return " ".join(str(value).split()).replace("|", "\\|")


def _first_line(value: object) -> str:
    return str(value).strip().split("\n", 1)[0]


def _stamp(value: str | None) -> str:
    return (value or "")[:16].replace("T", " ")


def render_template(folder: Path, name: str, **values: Any) -> str:
    environment = Environment(
        loader=FileSystemLoader([folder, SHARED_TEMPLATES]),
        undefined=StrictUndefined,
        autoescape=False,  # markdown; the panel escapes raw HTML when it shows it
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    environment.filters.update(cell=_cell, stamp=_stamp, first_line=_first_line)
    text = environment.get_template(name).render(**values)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


@dataclass
class StageContext:
    run: Run
    store: Store
    profile: Profile

    @property
    def clone(self) -> Path:
        return self.store.clone_dir(self.run.id)

    @property
    def spec(self) -> Path:
        return self.clone / self.run.spec_dir

    def log_path(self, name: str) -> Path:
        return self.store.run_dir(self.run.id) / "logs" / f"{time.time_ns()}-{name}.log"

    def output(self, stage: str, iteration: int, model: type[Model]) -> Model | None:
        return self.store.load_output(self.run.id, stage, iteration, model)

    def latest(self, stage: str, model: type[Model]) -> Model:
        output = self.output(stage, self.run.iterations.get(stage, 0), model)
        if output is None:
            raise LookupError(f"Stage {stage} has no result yet")
        return output

    def changes(self, stage_document: str) -> dict[str, str]:
        """Files changed in this step, without the document the orchestrator writes itself."""
        changes = changed_files(self.clone, self.run.checkpoint or "HEAD")
        changes.pop(f"{self.run.spec_dir}/{stage_document}", None)
        return changes


@dataclass(frozen=True)
class Turn:
    """One completed pass of a stage, as its document shows it."""

    number: int
    output: Any
    gate: GateResult | None
    review: Review | None
    decisions: list[DecisionRecord]


class Stage:
    key: str
    role: str | None = None  # None: the stage has no author, only checks and a reviewer
    reviewer: str | None = None
    output_model: type[BaseModel] | None = None
    gate_id: str
    document: str  # file name in the run's spec folder

    @property
    def folder(self) -> Path:
        return Path(inspect.getfile(type(self))).parent

    def prompt(self, name: str = "prompt.md") -> str:
        return (self.folder / name).read_text(encoding="utf-8")

    def task(self, ctx: StageContext) -> str:
        """What this turn is about. The engine adds feedback and gate failures to it."""
        raise NotImplementedError

    @contextmanager
    def environment(self, ctx: StageContext) -> Iterator[str]:
        """Anything that must run while the author works. Yields text to add to the task."""
        yield ""

    def review_task(self, ctx: StageContext) -> str:
        return f"Review `{ctx.run.spec_dir}/{self.document}`."

    def gate(self, ctx: StageContext, output: Any, gate: GateResult) -> None:
        raise NotImplementedError

    def wants_review(self, output: Any) -> bool:
        return True

    def outcome(self, ctx: StageContext, output: Any, gate: GateResult) -> Outcome:
        raise NotImplementedError

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        return {}

    def turns(self, ctx: StageContext, upto: int) -> list[Turn]:
        turns = []
        for number in range(1, upto + 1):
            output = ctx.output(self.key, number, self.output_model) if self.output_model else None
            decisions = [
                d for d in ctx.run.decisions if d.stage == self.key and d.iteration == number
            ]
            turns.append(
                Turn(
                    number,
                    output,
                    ctx.run.latest_gate(self.key, number),
                    ctx.output(f"review-{self.key}", number, Review),
                    decisions,
                )
            )
        return turns

    def render(self, ctx: StageContext, upto: int) -> str:
        turns = self.turns(ctx, upto)
        values = {"run": ctx.run, "turns": turns, "last": turns[-1] if turns else None}
        values |= self.template_values(ctx, turns)
        return render_template(self.folder, "output.md.j2", **values)

    def write(self, ctx: StageContext, upto: int) -> None:
        ctx.spec.mkdir(parents=True, exist_ok=True)
        path = ctx.spec / self.document
        path.write_text(self.render(ctx, upto), encoding="utf-8", newline="\n")


def feature_brief(run: Run) -> str:
    return (
        f"# Feature: {run.feature}\n\nThe user's description:\n\n{run.description}\n\n"
        "Your working directory is a clone of the target repository."
    )


def feature_diff(ctx: StageContext) -> str:
    """Everything the feature changed so far, without its own documents."""
    text = diff(ctx.clone, ctx.run.base_commit, exclude=ctx.run.spec_dir)
    if len(text) > MAX_DIFF_CHARS:
        text = text[:MAX_DIFF_CHARS] + "\n... (cut: read the changed files for the rest)"
    return f"# Diff of the feature\n\n```diff\n{text}\n```"


# --- checks shared by the gates ---


def check_read_only(ctx: StageContext, gate: GateResult, document: str) -> None:
    changed = sorted(ctx.changes(document))
    gate.add("no files changed", not changed, ", ".join(changed))


def check_allowed_files(
    ctx: StageContext, gate: GateResult, role: str, changes: dict[str, str]
) -> None:
    forbidden = sorted(
        path for path in changes if not ROLES[role].may_write(path, ctx.run.spec_dir, ctx.profile)
    )
    detail = f"the {ROLES[role].title} may not change: {', '.join(forbidden)}" if forbidden else ""
    gate.add("only allowed files changed", not forbidden, detail)


def check_findings(root: Path, review: Review) -> Review:
    """Drop findings that point at a file or a quote that does not exist."""

    def normalize(text: str) -> str:
        return " ".join(text.split())

    kept, dropped = [], []
    for finding in review.findings:
        path = (root / finding.file).resolve()
        inside = path.is_relative_to(root.resolve()) and path.is_file()
        quote = normalize(finding.quote)
        if inside and quote and quote in normalize(path.read_text("utf-8", errors="replace")):
            kept.append(finding)
        else:
            dropped.append(f"{finding.file}: {finding.quote[:80]}")
    return review.model_copy(update={"findings": kept, "dropped": dropped})
