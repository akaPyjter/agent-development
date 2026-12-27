"""The working files of runs in progress, and the list of repositories with history.

`runs/<id>/` holds `run.json` (written only by the worker), `events.jsonl`, `decisions/`
(written only by the panel), `outputs/` (what the agents returned) and `repo/` (the clone).
The folder is removed once the run has ended and its history is in your repository.
`repos.txt` lists those repositories, one path a line.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import IO, TypeVar

from pydantic import BaseModel, ValidationError

from agent_dev.core.models import Decision, Run, now

if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: IO[bytes]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: IO[bytes]) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


Model = TypeVar("Model", bound=BaseModel)
_repos_lock = threading.Lock()  # the panel may start two runs at the same moment


def write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:  # Windows: a reader has the file open for a moment
            if attempt == 19:
                raise
            time.sleep(0.05)


def read_text(path: Path) -> str:
    for attempt in range(20):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)
    raise AssertionError("unreachable")


def _remove_run_folder(folder: Path) -> None:
    """Delete a run's folder, `run.json` last: a half deleted one is still recognised."""

    def make_writable(function, path, _error) -> None:  # git marks its objects read-only
        os.chmod(path, stat.S_IWRITE)
        function(path)

    try:
        for entry in folder.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, onexc=make_writable)
            elif entry.name != "run.json":
                entry.unlink()
        (folder / "run.json").unlink(missing_ok=True)
        folder.rmdir()
    except OSError:
        pass  # a file is still open, for example the log of a worker; next time


class Store:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.runs_dir = workspace / "runs"
        self.repos_file = workspace / "repos.txt"

    def run_dir(self, run_id: int) -> Path:
        return self.runs_dir / str(run_id)

    def clone_dir(self, run_id: int) -> Path:
        return self.run_dir(run_id) / "repo"

    # --- runs ---

    def _ids(self) -> list[int]:
        if not self.runs_dir.is_dir():
            return []
        return sorted(int(p.name) for p in self.runs_dir.iterdir() if p.name.isdigit())

    def create(self, **fields: object) -> Run:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        run_id = int(datetime.now().strftime("%Y%m%d%H%M%S"))
        while True:
            try:
                self.run_dir(run_id).mkdir()
                break
            except FileExistsError:
                run_id += 1
        run = Run(id=run_id, **fields)
        self.save(run)
        return run

    def load(self, run_id: int) -> Run:
        path = self.run_dir(run_id) / "run.json"
        if not path.is_file():
            raise KeyError(f"There is no run {run_id}")
        return Run.model_validate_json(read_text(path))

    def save(self, run: Run) -> None:
        run.updated_at = now()
        write_atomic(self.run_dir(run.id) / "run.json", run.model_dump_json(indent=2))

    def list_runs(self) -> list[Run]:
        runs = []
        for run_id in reversed(self._ids()):
            try:
                runs.append(self.load(run_id))
            except (KeyError, ValidationError):
                continue
        return runs

    def remove_saved(self) -> None:
        """Delete the folders of runs whose history is complete in your repository."""
        for run in self.list_runs():
            if run.history_saved and not self.is_locked(run.id):
                _remove_run_folder(self.run_dir(run.id))

    # --- repositories with history ---

    def repos(self) -> list[Path]:
        if not self.repos_file.is_file():
            return []
        return [Path(line) for line in read_text(self.repos_file).splitlines() if line.strip()]

    def remember_repo(self, repo: Path) -> None:
        with _repos_lock:
            known = self.repos()
            if repo not in known:
                write_atomic(self.repos_file, "".join(f"{path}\n" for path in [*known, repo]))

    # --- events ---

    def event(self, run_id: int, message: str) -> None:
        line = json.dumps({"at": now(), "message": message}, ensure_ascii=False)
        with (self.run_dir(run_id) / "events.jsonl").open("a", encoding="utf-8") as file:
            file.write(line + "\n")

    def events(self, run_id: int) -> list[dict[str, str]]:
        path = self.run_dir(run_id) / "events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in read_text(path).splitlines() if line.strip()]

    # --- decisions ---

    def add_decision(self, run_id: int, decision: Decision) -> None:
        folder = self.run_dir(run_id) / "decisions"
        folder.mkdir(exist_ok=True)
        write_atomic(folder / f"{time.time_ns()}.json", decision.model_dump_json(indent=2))

    def next_decision(self, run: Run) -> Decision | None:
        """The first decision that answers the open question. Older ones are ignored."""
        folder = self.run_dir(run.id) / "decisions"
        if run.question is None or not folder.is_dir():
            return None
        actions = {option.action for option in run.question.options}
        for path in sorted(folder.glob("*.json")):
            decision = Decision.model_validate_json(read_text(path))
            if decision.question_id == run.question.id and decision.action in actions:
                return decision
        return None

    # --- agent outputs ---

    def save_output(self, run_id: int, stage: str, iteration: int, output: BaseModel) -> None:
        folder = self.run_dir(run_id) / "outputs"
        folder.mkdir(exist_ok=True)
        write_atomic(folder / f"{stage}-{iteration}.json", output.model_dump_json(indent=2))

    def load_output(
        self, run_id: int, stage: str, iteration: int, model: type[Model]
    ) -> Model | None:
        path = self.run_dir(run_id) / "outputs" / f"{stage}-{iteration}.json"
        if not path.is_file():
            return None
        return model.model_validate_json(read_text(path))

    def drop_outputs(self, run_id: int, stage: str, iteration: int) -> None:
        """Forget a turn that starts again: its result, review, challenges and evidence."""
        for path in (self.run_dir(run_id) / "outputs").glob(f"*{stage}-{iteration}.json"):
            path.unlink()

    # --- one worker per run ---

    @contextmanager
    def lock(self, run_id: int, wait_seconds: float = 0.0) -> Iterator[bool]:
        """Yield True while holding the run's lock, or False if another process holds it.

        The operating system drops the lock when a process dies, also when it is killed.
        """
        with (self.run_dir(run_id) / "worker.lock").open("a+b") as handle:
            deadline = time.monotonic() + wait_seconds
            while not (locked := _try_lock(handle)) and time.monotonic() < deadline:
                time.sleep(0.2)
            try:
                yield locked
            finally:
                if locked:
                    _unlock(handle)

    def is_locked(self, run_id: int) -> bool:
        with self.lock(run_id) as locked:
            return not locked
