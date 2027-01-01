"""Pages of the panel. Plain server-rendered HTML, no JavaScript."""

from __future__ import annotations

import re
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from markupsafe import Markup

from agent_dev import config
from agent_dev.agents.simulated import load_scenarios
from agent_dev.core.engine import new_run, open_store
from agent_dev.core.flow import automatic_reply
from agent_dev.core.models import (
    FINAL_STATUSES,
    Decision,
    DecisionRecord,
    Run,
    Status,
    Step,
)
from agent_dev.core.store import Store
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.story.stage import LOOKS
from agent_dev.target import history
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import GitError, inspect_repo
from agent_dev.web.folder_dialog import DialogError, choose_folder
from agent_dev.web.worker import spawn_worker

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["stamp"] = lambda value: (value or "")[:19].replace("T", " ")
markdown = MarkdownIt("commonmark", {"html": False}).enable("table")

REFERENCE = EXAMPLES_DIR / "filter-tasks"
STARTING_SECONDS = 10
STEPS = (
    (Step.START, "Start checks"),
    (Step.ANALYSIS, "Analyst"),
    (Step.STORY, "Product Owner"),
    (Step.APPROVAL, "Your approval"),
    (Step.TECH_DESIGN, "Architect"),
    (Step.DEVELOPMENT, "Developer"),
    (Step.QA, "QA"),
    (Step.DELIVERY, "Delivery"),
    (Step.ACCEPTANCE, "Your review"),
)
# the two steps that are yours have no document of their own: they show the one you judged
STEP_DOCUMENT = {Step.APPROVAL: "story", Step.ACCEPTANCE: "delivery"}


@dataclass(frozen=True)
class RunView:
    """A run as the panel shows it: from this computer, or read back from a repository."""

    run: Run
    files: Path | None  # holds the stage documents, `mockups/` and `screenshots/`
    events: list[dict[str, str]]
    live: bool  # False: history only, nothing can be done with it


def _view(store: Store, run_id: int) -> RunView:
    try:
        run = store.load(run_id)
    except KeyError:
        run = None
    if run and not run.history_saved:
        files = store.clone_dir(run_id) / run.spec_dir if run.spec_dir else None
        return RunView(run, files, store.events(run_id), live=True)
    for entry in history.entries(store.repos()):
        if entry.run.id == run_id:
            events = history.read_events(entry.folder)
            return RunView(entry.run, entry.folder, events, live=False)
    if run:
        raise HTTPException(
            404,
            f"The history of run {run_id} is not in {run.repo} now. "
            "Is another branch checked out there?",
        )
    raise HTTPException(404, f"There is no run {run_id}")


async def _form(request: Request) -> dict[str, str]:
    """For forms whose fields depend on what is asked."""
    return {key: str(value) for key, value in (await request.form()).items()}


FormData = Annotated[dict[str, str], Depends(_form)]


def _start_worker(request: Request, store: Store, run_id: int) -> None:
    request.app.state.spawned[run_id] = (time.monotonic(), len(store.events(run_id)))
    spawn_worker(store, run_id)


def _back(run_id: int) -> RedirectResponse:
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


# --- runs ---


@router.get("/", response_class=HTMLResponse)
def runs(request: Request):
    """Runs in progress on this computer, and the history kept in your repositories."""
    store = open_store()
    store.remove_saved()
    shown = {entry.run.id: entry.run for entry in history.entries(store.repos())}
    shown |= {run.id: run for run in store.list_runs() if not run.history_saved}
    newest_first = sorted(shown.values(), key=lambda run: (run.created_at, run.id), reverse=True)
    return templates.TemplateResponse(request, "runs.html", {"runs": newest_first})


def _new_run_form(request: Request, values: dict[str, str | bool], error: str = ""):
    scenarios = load_scenarios(REFERENCE)["scenarios"]
    context = {"values": values, "scenarios": scenarios, "error": error}
    return templates.TemplateResponse(
        request, "new_run.html", context, status_code=400 if error else 200
    )


@router.get("/runs/new", response_class=HTMLResponse)
def new_run_page(request: Request):
    feature = tomllib.loads((REFERENCE / "feature.toml").read_text(encoding="utf-8"))
    demos = config.load_settings().workspace_dir / "demo"
    repos = sorted(demos.glob("*/.git"), key=lambda p: p.stat().st_mtime) if demos.is_dir() else []
    values = {
        "repo": str(repos[-1].parent) if repos else "",
        "feature": feature["name"],
        "description": feature["description"].strip(),
        "scenario": "happy",
        "full_auto": False,
    }
    return _new_run_form(request, values)


@router.post("/runs/new/browse")
def browse(
    request: Request,
    repo: Annotated[str, Form()] = "",
    feature: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    scenario: Annotated[str, Form()] = "",
    full_auto: Annotated[bool, Form()] = False,
):
    """Open the folder dialog and give the form back, with everything else you had typed."""
    values = {
        "repo": repo.strip().strip('"'),
        "feature": feature,
        "description": description,
        "scenario": scenario,
        "full_auto": full_auto,
    }
    try:
        chosen = choose_folder(values["repo"])
        if chosen:
            values["repo"] = chosen
            inspect_repo(Path(chosen))  # say at once if this is not a git repository
    except (DialogError, GitError) as error:
        return _new_run_form(request, values, str(error))
    return _new_run_form(request, values)


@router.post("/runs")
def create_run(
    request: Request,
    repo: Annotated[str, Form()] = "",
    feature: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    scenario: Annotated[str, Form()] = "",
    full_auto: Annotated[bool, Form()] = False,
):
    values = {
        "repo": repo.strip().strip('"'),
        "feature": feature.strip(),
        "description": description.strip(),
        "scenario": scenario,
        "full_auto": full_auto,
    }
    try:
        if not values["repo"]:
            raise ValueError("Give the path of a git repository.")
        if not 0 < len(values["feature"]) <= 80:
            raise ValueError("Give the feature a name of up to 80 characters.")
        if not values["description"]:
            raise ValueError("Describe the feature.")
        if scenario and scenario not in load_scenarios(REFERENCE)["scenarios"]:
            raise ValueError("Unknown scenario.")
        root = inspect_repo(Path(values["repo"]).expanduser()).root
        if scenario and load_profile(root).reference_feature is None:
            raise ValueError(
                "Simulation works on the example app only. Create it with "
                "`uv run agent-dev demo`, or choose real agents."
            )
    except Exception as error:  # shown on the form
        return _new_run_form(request, values, str(error))
    run = new_run(str(root), values["feature"], values["description"], scenario or None, full_auto)
    _start_worker(request, open_store(), run.id)
    return _back(run.id)


def _documents(run: Run, files: Path | None) -> list[dict[str, object]]:
    if not files:
        return []
    documents = []
    for stage in STAGES.values():
        path = files / stage.document
        if path.is_file() and history.is_inside(path, files):
            html = markdown.render(path.read_text(encoding="utf-8", errors="replace"))
            for name in ("mockups", "screenshots"):
                html = html.replace(f'href="{name}/', f'href="/runs/{run.id}/{name}/')
            documents.append({"key": stage.key, "name": stage.document, "html": Markup(html)})
    wanted = {Step.APPROVAL: {"analysis", "story"}}.get(run.step)
    for document in documents:
        last = document is documents[-1]
        document["open"] = document["key"] in wanted if wanted else last
    return documents


def _files(files: Path | None, folder: str, suffix: str) -> list[str]:
    return sorted(p.name for p in (files / folder).glob(f"*{suffix}")) if files else []


def _mockups(files: Path | None) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each mockup with its looks, as (look, path under mockups/). No look once one is chosen."""
    found: dict[str, list[tuple[str, str]]] = {}
    for look in ("", *LOOKS):
        folder = f"{look}/" if look else ""
        for name in _files(files, f"mockups/{look}", ".html"):
            found.setdefault(name, []).append((look, folder + name))
    return sorted(found.items())


def _your_decisions(run: Run, step: str) -> list[DecisionRecord]:
    if step in STEP_DOCUMENT:
        return [d for d in run.decisions if d.kind == step]
    return [d for d in run.decisions if d.stage == step == Step.START]


def _tabs(run: Run, documents: list[dict[str, object]]) -> list[dict[str, object]]:
    """The progress bar. A step can be opened once it is reached or has something to show."""
    order = [step for step, _ in STEPS]
    current = len(order) if run.step == Step.DONE else order.index(run.step)
    written = {document["key"] for document in documents}
    tabs = []
    for i, (step, label) in enumerate(STEPS):
        state = "done" if i < current else "current" if i == current else "todo"
        # a run that went back (bugs, comments) has results in steps that are "todo" again
        if step == Step.START:
            has_content = run.latest_gate("start") is not None
        elif step in STEP_DOCUMENT:
            has_content = bool(_your_decisions(run, step))
        else:
            has_content = step in written
        opens = state != "todo" or has_content
        tabs.append({"key": step.value, "label": label, "state": state, "opens": opens})
    return tabs


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: int, step: str = ""):
    store = open_store()
    store.remove_saved()
    view = _view(store, run_id)
    run, events = view.run, view.events
    decided = store.next_decision(run) or automatic_reply(run) if view.live else None
    sent = run.status == Status.WAITING and decided is not None
    # A worker that has just asked you something may hold the lock a moment longer.
    # The page must not reload then, or it would wipe the comment you are typing.
    asking = run.status == Status.WAITING and not sent
    busy = view.live and store.is_locked(run_id) and not asking
    started_at, events_then = request.app.state.spawned.get(run_id, (-STARTING_SECONDS * 2, -1))
    since = time.monotonic() - started_at
    # the run has ended, and its history is still only on this side
    unsaved = (
        view.live
        and run.status in FINAL_STATUSES
        and bool(run.history_dir)
        and not run.history_saved
    )
    # Resume was pressed, and the new worker has not written anything yet
    resuming = (
        (run.status in (Status.PAUSED, Status.FAILED) or unsaved)
        and since <= STARTING_SECONDS
        and len(events) == events_then
    )
    needs_worker = view.live and (run.status == Status.RUNNING or sent or resuming)
    stalled = needs_worker and not busy and since > STARTING_SECONDS
    documents = _documents(run, view.files)
    mockups = _mockups(view.files)
    screenshots = _files(view.files, "screenshots", ".png")
    calls = run.usage
    latest = list(reversed(events))[:40]

    tabs = _tabs(run, documents)
    selected = step if any(t["key"] == step and t["opens"] for t in tabs) else ""
    if selected:  # one step only
        wanted = STEP_DOCUMENT.get(selected, selected)
        documents = [{**d, "open": True} for d in documents if d["key"] == wanted]
        mockups = mockups if wanted == "story" else []
        screenshots = screenshots if selected == Step.QA else []
        calls = [call for call in run.usage if call.stage == selected]

    context = {
        "run": run,
        "busy": busy,
        "sent": sent,
        "asking": asking and view.live,
        "stalled": stalled,
        "resuming": resuming,
        "refresh": busy or (needs_worker and not stalled),
        "tabs": tabs,
        "selected": selected,
        "documents": documents,
        "mockups": mockups,
        "screenshots": screenshots,
        "calls": calls,
        "events": latest,
        "start_gate": run.latest_gate("start") if selected == Step.START else None,
        "decisions": _your_decisions(run, selected) if selected else [],
        "read_only": not view.live,
        "unsaved": unsaved,
        "history_root": history.HISTORY_DIR,
    }
    return templates.TemplateResponse(request, "run.html", context)


@router.post("/runs/{run_id}/decisions")
def decide(request: Request, run_id: int, form: FormData):
    store = open_store()
    view = _view(store, run_id)
    question = view.run.question
    if not view.live or question is None or question.id != form.get("question_id"):
        return _back(run_id)  # the page was old; show the run as it is now
    option = next((o for o in question.options if o.action == form.get("action")), None)
    if option is None:
        raise HTTPException(400, "Unknown action")
    text = _clean(form.get("text", "")) if option.text != "none" else ""
    if option.text == "required" and not text:
        raise HTTPException(400, f'"{option.label}" needs a comment. Go back and write one.')
    # your own words win over a picked option; the engine fills in what is still empty
    answers = {
        field.id: _clean(form.get(f"own-{field.id}", "")) or form.get(f"answer-{field.id}", "")
        for field in question.fields
    }
    decision = Decision(question_id=question.id, action=option.action, text=text, answers=answers)
    store.add_decision(run_id, decision)
    _start_worker(request, store, run_id)
    return _back(run_id)


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


@router.post("/runs/{run_id}/resume")
def resume(request: Request, run_id: int):
    store = open_store()
    if _view(store, run_id).live:
        _start_worker(request, store, run_id)
    return _back(run_id)


def _artifact(run_id: int, folder: str, name: str, pattern: str) -> Path:
    files = _view(open_store(), run_id).files
    if files and re.fullmatch(pattern, name):
        path = files / folder / name
        if path.is_file() and history.is_inside(path, files):
            return path
    raise HTTPException(404, "No such file")


@router.get("/runs/{run_id}/mockups/{name:path}")
def mockup(run_id: int, name: str):
    looks = "|".join(LOOKS)
    path = _artifact(run_id, "mockups", name, rf"(({looks})/)?[\w\-]+\.html")
    # written by an agent: no scripts, no requests, and only our own page may frame it
    policy = (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        "frame-ancestors 'self'"
    )
    return FileResponse(path, media_type="text/html", headers={"content-security-policy": policy})


@router.get("/runs/{run_id}/screenshots/{name}")
def screenshot(run_id: int, name: str):
    path = _artifact(run_id, "screenshots", name, r"[\w\-]+\.png")
    return FileResponse(path, media_type="image/png")


# --- settings ---


def _settings_page(request: Request, values: dict[str, str], errors: list[str], saved: bool):
    per_job = {f"{job.key}_{part}" for job in config.JOBS for part in config.JOB_PARTS}
    context = {
        "values": values,
        "errors": errors,
        "saved": saved,
        "env_file": config.env_file(),
        "jobs": config.JOBS,
        "general": [field for field in config.FIELDS if field.key not in per_job],
        "models": config.SUGGESTED_MODELS,
        "efforts": config.EFFORTS,
    }
    return templates.TemplateResponse(
        request, "settings.html", context, status_code=400 if errors else 200
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: bool = False):
    values = config.read_values()
    return _settings_page(request, values, config.problems(values), saved)


@router.post("/settings")
def save_settings(request: Request, form: FormData):
    updates = {key: value for key, value in form.items() if key in config.FIELDS_BY_KEY}
    for key, value in updates.items():
        if config.FIELDS_BY_KEY[key].kind == "models":  # the page shows one per line
            updates[key] = ",".join(value.replace(",", " ").split())
    if errors := config.save_settings(updates):
        return _settings_page(request, {**config.read_values(), **updates}, errors, False)
    return RedirectResponse("/settings?saved=1", status_code=303)
