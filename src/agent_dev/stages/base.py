"""What every stage has: a role, a gate and a document. Each stage lives in its own folder."""

from __future__ import annotations

import inspect
import re
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel

from agent_dev.agents.roles import ROLES
from agent_dev.config import Settings, load_settings
from agent_dev.core.flow import Outcome
from agent_dev.core.models import Challenges, DecisionRecord, GateResult, Review, Run
from agent_dev.core.store import Store
from agent_dev.stages import challenges
from agent_dev.target import knowledge, project_files
from agent_dev.target.evidence import address, addresses, is_quoted
from agent_dev.target.knowledge import KnowledgeChange, KnowledgeReport, KnowledgeUpdate
from agent_dev.target.profile import Profile
from agent_dev.target.workspace import changed_files, diff, drop_noise

SHARED_TEMPLATES = Path(__file__).parent / "_shared"
MAX_DIFF_CHARS = 60_000
Model = TypeVar("Model", bound=BaseModel)
# how a stage asks an agent while it keeps files: role, part of the turn, system prompt, task,
# form of the answer and what the call is for
Ask = Callable[[str, str, str, str, type[BaseModel], str], Any]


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
    settings: Settings = field(default_factory=load_settings)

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

    def user_words(self) -> str:
        """All that the user wrote in this run: what a source `user` may quote."""
        said = [self.run.description]
        for decision in self.run.decisions:
            if not decision.auto:  # what full auto chose, nobody has said
                said += [decision.text, *decision.answers.values()]
        return "\n".join(said)

    def clean_up_after_checks(self, changes: dict[str, str], stage_document: str) -> None:
        """Undo what commands of the repository left behind.

        The stage document stays: it is there already when the author answers a challenge, and
        may be the proof.
        """
        keep = {*changes, f"{self.run.spec_dir}/{stage_document}"}
        drop_noise(self.clone, keep, since=self.run.checkpoint)


@dataclass(frozen=True)
class Assignment:
    """What the author is asked in this turn."""

    prompt: str
    output_model: type[BaseModel]
    label: str = ""  # tells turns of different kinds apart, for example "pass 2, check"
    model: str = ""  # instead of the role's own setting
    effort: str = ""


@dataclass(frozen=True)
class Turn:
    """One completed turn of a stage, as its document shows it."""

    number: int
    output: Any
    gate: GateResult | None
    review: Review | None
    decisions: list[DecisionRecord]
    challenges: Challenges | None
    knowledge: Any  # what came of keeping files, a `report_model` of the stage


class Stage:
    key: str
    role: str | None = None  # None: the stage has no author, only checks and a reviewer
    reviewer: str | None = None
    challenger: str = "challenger"  # the role that questions the result, see `challenge.md`
    output_model: type[BaseModel] | None = None  # how the result is kept
    report_model: type[BaseModel] = KnowledgeReport  # what `keep` saves
    gate_id: str
    document: str  # file name in the run's spec folder
    plan_model: type[BaseModel] | None = None  # set: the author plans before it does anything

    @property
    def folder(self) -> Path:
        return Path(inspect.getfile(type(self))).parent

    def prompt(self, name: str = "prompt.md") -> str:
        return (self.folder / name).read_text(encoding="utf-8")

    def assignment(self, ctx: StageContext) -> Assignment:
        return Assignment(self.prompt(), self.output_model)

    def task(self, ctx: StageContext) -> str:
        """What this turn is about. The engine adds feedback and gate failures to it."""
        raise NotImplementedError

    # A stage with a `plan_model` has its author plan first. The plan is checked by code, and the
    # same session then does the job with the plan in front of it.

    def plan_task(self, ctx: StageContext) -> str:
        return f"{self.task(ctx)}\n\n{self.prompt('plan.md')}"

    def plan_gate(self, ctx: StageContext, plan: Any, gate: GateResult) -> None:
        raise NotImplementedError

    def plan_text(self, ctx: StageContext, plan: Any) -> str:
        """The checked plan, as the author is told it again."""
        raise NotImplementedError

    def build_note(self, ctx: StageContext, plan_text: str) -> str:
        return f"{self.prompt('build.md')}\n\n# The plan that you accepted\n\n{plan_text}"

    def skills(self, ctx: StageContext, part: str) -> tuple[str, ...]:
        """The skills of `agents/skills.py` that the author gets for a call."""
        return ()

    def stopped_by(self, plan: Any) -> BaseModel | None:
        """The result of the turn when the plan says that the job cannot be done yet."""
        return None

    def known_pages(self, ctx: StageContext) -> set[str]:
        """Pages of the web that the author may open and name as a source without a search.

        Those in your own words, and no others: feedback and gate messages repeat what agents
        wrote, and an address that one of them made up must not become a known page that way.
        """
        return addresses(ctx.user_words())

    def collect(self, ctx: StageContext, answer: BaseModel, model: str) -> BaseModel:
        """Turn what the author returned into what is kept (`output_model`)."""
        return answer

    @contextmanager
    def environment(self, ctx: StageContext) -> Iterator[str]:
        """Anything that must run while the author works. Yields text to add to the task."""
        yield ""

    def review_prompt(self) -> str:
        return self.prompt("review.md")

    def review_task(self, ctx: StageContext) -> str:
        return f"Review `{ctx.run.spec_dir}/{self.document}`."

    def gate(self, ctx: StageContext, output: Any, gate: GateResult) -> None:
        raise NotImplementedError

    def wants_review(self, output: Any) -> bool:
        return True

    # A stage whose folder has a `challenge.md` is challenged once per run, by the Analyst unless
    # the stage names another `challenger`.

    def wants_challenge(self, output: Any) -> bool:
        return (self.folder / "challenge.md").is_file()

    def challenge_prompt(self) -> str:
        return challenges.prompt(self.folder)

    def challenge_task(self, ctx: StageContext) -> str:
        document = f"The result to challenge is `{ctx.run.spec_dir}/{self.document}`."
        return "\n\n".join([feature_brief(ctx, ("product", "spec")), document])

    # KNOWLEDGE_BASE.md: either the result brings changes along, or the Analyst is asked for them.

    def knowledge_changes(self, output: Any) -> list[KnowledgeChange]:
        return []

    def knowledge_task(self, ctx: StageContext, output: Any) -> str:
        """What the Analyst needs for that. Empty: this result does not call for an update."""
        return ""

    def keep(self, ctx: StageContext, output: Any, iteration: int, ask: Ask) -> str:
        """Bring files of the repository up to date once the result is checked.

        Makes at most one agent call. Returns what to report, or an empty string.
        """
        changes = self.knowledge_changes(output)
        if task := self.knowledge_task(ctx, output):
            prompt, form = self.prompt("knowledge.md"), KnowledgeUpdate
            label = "keeps the knowledge base"
            changes = ask("knowledge", "knowledge", prompt, task, form, label).changes
        if not changes:
            return ""
        report = knowledge.update(ctx.clone, changes, ctx.user_words())
        ctx.store.save_output(ctx.run.id, f"knowledge-{self.key}", iteration, report)
        return (
            f"{knowledge.FILE_NAME}: {len(report.applied)} change(s), "
            f"{len(report.refused)} left out"
        )

    def settle(self, ctx: StageContext, iteration: int, look: str) -> None:
        """You approved the result of this stage. `look`: the mockups you chose, if you did.

        When a worker is stopped before your decision is saved, this happens again.
        """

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
                    ctx.output(f"challenge-{self.key}", number, Challenges),
                    ctx.output(f"knowledge-{self.key}", number, self.report_model),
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


def feature_brief(ctx: StageContext, files: tuple[str, ...] = ()) -> str:
    """What every task begins with. `files` are the project files that concern the role."""
    run = ctx.run
    parts = [
        f"# Feature: {run.feature}",
        f"The user's description:\n\n{run.description}",
        "Your working directory is a clone of the target repository.",
        knowledge.pointer(ctx.clone),
        *project_files.pointers(ctx.clone, files),
    ]
    return "\n\n".join(filter(None, parts))


def feature_diff(ctx: StageContext) -> str:
    """Everything the feature changed so far, without its own documents and the kept files."""
    exclude = [ctx.run.spec_dir]
    for kept in (knowledge.FILE, *project_files.FILES.values()):
        path = kept.find(ctx.clone)
        exclude.append(path.name if path else kept.name)
    text = diff(ctx.clone, ctx.run.base_commit, exclude)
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


def check_sources(ctx: StageContext, gate: GateResult, urls: Iterable[str]) -> None:
    """A source is a page that a search returned or that you named, not one from memory."""
    seen = set(ctx.run.progress.pages)
    unseen = [url for url in urls if address(url) not in seen]
    gate.add("every source was seen", not unseen, ", ".join(unseen))


def is_proven(root: Path, file: str, quote: str, searched: str) -> bool:
    """A quote that is in its file, or, for what does not exist, where it was searched for."""
    return is_quoted(root, file, quote) or bool(not quote and searched.strip())


def check_findings(root: Path, review: Review) -> Review:
    """Drop findings that point at a file or a quote that does not exist."""
    kept = [f for f in review.findings if is_quoted(root, f.file, f.quote)]
    dropped = [f"{f.file}: {f.quote[:80]}" for f in review.findings if f not in kept]
    return review.model_copy(update={"findings": kept, "dropped": dropped})
