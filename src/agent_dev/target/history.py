"""The history of your runs, kept in your repository: `.agent-dev/history/<date>-<feature>/`.

Each run has a folder of its own, brought up to date whenever the run stops and committed once
when it ends. The panel reads finished runs back from these files. They are only shown: nothing
in them starts or steers a run, so made-up history in a repository can do no harm.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.models import Run, Status, Step
from agent_dev.core.store import Store, read_text, write_atomic
from agent_dev.paths import PROJECT_ROOT
from agent_dev.stages.base import render_template
from agent_dev.target.workspace import HISTORY_DIR, commit_folder, write_patch

PATCH = "changes.patch"
TEXT_SUFFIXES = (".md", ".html", ".txt", ".json")
RESULTS = {
    Status.RUNNING: "running",
    Status.WAITING: "waiting for your decision",
    Status.PAUSED: "paused",
    Status.FAILED: "stopped by a problem",
    Status.STOPPED: "stopped",
    Status.DONE: "accepted",
    Status.ABANDONED: "abandoned",
}
Scrub = Callable[[str], str]


def folder_name(repo: Path, created_at: str, slug: str, taken: Iterable[str]) -> str:
    """`2026-12-26-1843-<slug>`, numbered if that name is in use."""
    stem = f"{created_at[:16].replace('T', '-').replace(':', '')}-{slug}"
    used, name, number = set(taken), stem, 2
    while name in used or (repo / HISTORY_DIR / name).exists():
        name, number = f"{stem}-{number}", number + 1
    return name


# --- writing ---


def write(run: Run, store: Store) -> None:
    """Bring the run's folder in your repository up to date."""
    repo = Path(run.repo)
    if not (repo / ".git").exists():
        raise EnvironmentFailure(f"{repo} is not a git repository (any more)")
    folder = repo / HISTORY_DIR / run.history_dir
    folder.mkdir(parents=True, exist_ok=True)
    scrub = _scrubber(run, store)
    clone = store.clone_dir(run.id)
    if run.spec_dir and (clone / run.spec_dir).is_dir():
        _copy_stage_files(clone / run.spec_dir, folder, scrub)
    _update_patch(run, clone, folder)

    safe = Run.model_validate(_scrub_data(run.model_dump(mode="json"), scrub))
    events = _scrub_data(store.events(run.id), scrub)
    lines = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)
    write_atomic(folder / "run.json", safe.model_dump_json(indent=2))
    write_atomic(folder / "events.jsonl", lines)
    write_atomic(folder / "history.md", _summary(safe, events, folder))


def commit(run: Run) -> str:
    """Commit the run's folder. Returns why that did not happen, or an empty string."""
    message = f"agent-dev: history of {run.feature} ({RESULTS[run.status]})"
    return commit_folder(Path(run.repo), f"{HISTORY_DIR}/{run.history_dir}", message)


def _path_pattern(folder: Path) -> re.Pattern[str]:
    """One folder however it is written: either slash, doubled, or as Git Bash writes it."""
    pieces = [re.escape(part) for part in re.split(r"[\\/]+", str(folder)) if part]
    if drive := re.fullmatch(r"([A-Za-z]):", pieces[0]):
        pieces[0] = rf"(?:{drive[1]}:|/{drive[1]}(?=[\\/]))"
    start = r"[\\/]+" if str(folder).startswith(("/", "\\")) else ""
    return re.compile(start + r"[\\/]+".join(pieces) + r"(?![\w~-])(?!\.\w)", re.IGNORECASE)


def _scrubber(run: Run, store: Store) -> Scrub:
    """Hide where things are on this computer: the files may end up on a server."""
    places = {
        store.clone_dir(run.id): "<clone>",
        store.run_dir(run.id): "<run>",
        store.workspace: "<workspace>",
        Path(run.repo): "<repo>",
        PROJECT_ROOT: "<agent-dev>",
        Path.home(): "~",
    }
    # the longest first: the clone lies inside the workspace, which may lie inside your home
    ordered = sorted(places.items(), key=lambda item: len(str(item[0])), reverse=True)
    rules = [(_path_pattern(folder), name) for folder, name in ordered if len(folder.parts) > 1]

    def scrub(text: str) -> str:
        for pattern, name in rules:
            text = pattern.sub(lambda _match, name=name: name, text)
        return text

    return scrub


def _scrub_data(value: object, scrub: Scrub) -> object:
    match value:
        case str():
            return scrub(value)
        case list():
            return [_scrub_data(item, scrub) for item in value]
        case dict():
            return {key: _scrub_data(item, scrub) for key, item in value.items()}
    return value


def _copy_stage_files(source: Path, folder: Path, scrub: Scrub) -> None:
    """The stage documents, mockups and screenshots."""
    copied = set()
    for path in sorted(source.rglob("*")):
        # a link must not pull a file from elsewhere into your repository
        if not path.is_file() or not is_inside(path, source):
            continue
        target = folder / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in TEXT_SUFFIXES:
            write_atomic(target, scrub(path.read_text(encoding="utf-8", errors="replace")))
        else:
            shutil.copyfile(path, target)
        copied.add(target)
    for name in ("mockups", "screenshots"):  # a later version may have dropped some
        for old in sorted((folder / name).rglob("*"), reverse=True):  # files before their folder
            if old.is_file() and old not in copied:
                old.unlink()
            elif old.is_dir() and not any(old.iterdir()):
                old.rmdir()


def _update_patch(run: Run, clone: Path, folder: Path) -> None:
    """The code of a run that was not accepted. An accepted one is on your branch."""
    patch, attributes = folder / PATCH, folder / ".gitattributes"
    # during the start checks no agent has worked yet: what differs was made by `setup`
    if run.status != Status.DONE and run.step != Step.START:
        if not (run.base_commit and (clone / ".git").is_dir()):
            return  # nothing to make it from: keep what an earlier stop wrote
        write_patch(clone, run.base_commit, run.spec_dir, patch)
        if patch.stat().st_size:
            # byte for byte, or git may not apply it after a checkout
            write_atomic(attributes, f"{PATCH} -text\n")
            return
    patch.unlink(missing_ok=True)
    attributes.unlink(missing_ok=True)


def _summary(run: Run, events: list[dict[str, str]], folder: Path) -> str:
    """`history.md`: the run as you would read it."""
    files = sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.is_file() and path.name not in ("history.md", ".gitattributes")
    )
    return render_template(
        Path(__file__).parent,
        "history.md.j2",
        run=run,
        result=RESULTS[run.status],
        events=events,
        files=files,
    )


# --- reading ---


@dataclass(frozen=True)
class Entry:
    run: Run
    folder: Path


def is_inside(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())


def entries(repos: Iterable[Path]) -> list[Entry]:
    """Every run whose history can be read in these repositories."""
    found = []
    for repo in repos:
        for file in sorted((repo / HISTORY_DIR).glob("*/run.json")):
            if not is_inside(file, repo):
                continue
            try:
                run = Run.model_validate_json(read_text(file))
            except (OSError, ValueError):  # unreadable, or not written by us
                continue
            run.repo, run.history_dir = str(repo), file.parent.name
            found.append(Entry(run, file.parent))
    return found


def read_events(folder: Path) -> list[dict[str, str]]:
    file = folder / "events.jsonl"
    if not file.is_file() or not is_inside(file, folder):
        return []
    events = []
    for line in read_text(file).splitlines():
        try:
            event = json.loads(line)
            events.append({"at": str(event["at"]), "message": str(event["message"])})
        except (ValueError, KeyError, TypeError):
            continue
    return events
