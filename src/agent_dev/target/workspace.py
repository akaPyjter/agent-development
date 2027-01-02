"""Git work on your repository and on the run's clone.

In your repository the program writes only the history folder of its runs, commits that folder
when a run ends, and fetches one branch when you accept a result.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent_dev.core.errors import EnvironmentFailure

GIT_TIMEOUT_SECONDS = 300
# The history of runs, in your repository. The clone never contains it.
HISTORY_DIR = ".agent-dev/history"
NOT_HISTORY = f":(exclude){HISTORY_DIR}"
# While one of these is under way, a commit of ours would get in your way.
OPERATIONS = (
    ("MERGE_HEAD", "a merge"),
    ("rebase-merge", "a rebase"),
    ("rebase-apply", "a rebase"),
    ("CHERRY_PICK_HEAD", "a cherry-pick"),
    ("REVERT_HEAD", "a revert"),
    ("BISECT_LOG", "a bisect"),
)
# Never part of a feature, also when the target repository forgot to ignore them.
NOISE = (
    "__pycache__/",
    "*.pyc",
    ".pytest_cache/",
    ".ruff_cache/",
    ".mypy_cache/",
    ".venv/",
    "node_modules/",
    "/.agent-dev/tmp/",  # results of the Developer's own test runs
)


class GitError(EnvironmentFailure):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_TIMEOUT_SECONDS,
    )
    if check and result.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed in {cwd}:\n{result.stderr.strip()}")
    return result


def _lines(cwd: Path, *args: str) -> list[str]:
    return [line for line in git(cwd, *args).stdout.splitlines() if line]


@dataclass(frozen=True)
class RepoState:
    root: Path
    branch: str | None  # None when HEAD is detached
    commit: str | None  # None when there are no commits yet
    dirty: list[str]


def inspect_repo(path: Path) -> RepoState:
    if not path.is_dir():
        raise GitError(f"There is no folder {path}")
    top = git(path, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        raise GitError(f"{path} is not a git repository")
    root = Path(top.stdout.strip())
    commit = git(root, "rev-parse", "--verify", "-q", "HEAD", check=False).stdout.strip()
    branch = git(root, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    # history you have not committed is not a change of yours
    dirty = _lines(root, "status", "--porcelain", "--", ".", NOT_HISTORY)
    return RepoState(root, branch or None, commit or None, dirty)


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD").stdout.strip()


# --- the clone ---


def clone(source: Path, destination: Path, state: RepoState) -> None:
    """Clone committed code only, then cut the link back to your repository."""
    command = ["clone", "--quiet", "-c", "core.autocrlf=input", "-c", "core.longpaths=true"]
    if state.branch:
        command += ["--branch", state.branch]
    git(destination.parent, *command, str(source), str(destination))
    git(destination, "remote", "remove", "origin")
    # agents and checks do not see earlier history; commits in the clone keep it unchanged
    git(destination, "sparse-checkout", "set", "--no-cone", "/*", f"!/{HISTORY_DIR}/")
    if not state.branch:
        git(destination, "checkout", "--quiet", state.commit)
    if not git(destination, "config", "user.name", check=False).stdout.strip():
        git(destination, "config", "user.name", "agent-dev")
        git(destination, "config", "user.email", "agent-dev@localhost")
    _exclude(destination, NOISE)


def remove_clone(clone_dir: Path) -> None:
    """Delete a run's clone, before cloning again."""
    _guard_location(clone_dir)

    def make_writable(function, path, _error) -> None:  # git marks its objects read-only
        os.chmod(path, stat.S_IWRITE)
        function(path)

    if clone_dir.exists():
        shutil.rmtree(clone_dir, onexc=make_writable)


def start_branch(clone_dir: Path, name: str) -> None:
    git(clone_dir, "checkout", "--quiet", "-B", name)


def _exclude(clone_dir: Path, patterns: list[str] | tuple[str, ...]) -> None:
    path = clone_dir / ".git" / "info" / "exclude"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write("".join(f"{pattern}\n" for pattern in patterns))


def _guard_location(clone_dir: Path) -> None:
    """Destructive operations run only on a run's own clone."""
    if clone_dir.name != "repo" or clone_dir.parent.parent.name != "runs":
        raise GitError(f"Refusing to change {clone_dir}: it is not a run clone")


def _guard(clone_dir: Path) -> None:
    _guard_location(clone_dir)
    if not (clone_dir / ".git").is_dir():
        raise GitError(f"The clone {clone_dir} is missing")


def reset_to(clone_dir: Path, commit: str) -> None:
    _guard(clone_dir)
    git(clone_dir, "reset", "--quiet", "--hard", commit)
    git(clone_dir, "clean", "--quiet", "-fd")


def snapshot(clone_dir: Path) -> str:
    """The clone's files as they are now, kept as a commit that is on no branch."""
    _guard(clone_dir)
    _add_all(clone_dir)
    tree = git(clone_dir, "write-tree").stdout.strip()
    command = ("commit-tree", tree, "-p", "HEAD", "-m", "agent-dev: snapshot")
    return git(clone_dir, *command).stdout.strip()


def restore(clone_dir: Path, commit: str, saved: str | None) -> None:
    """The files of a snapshot, as uncommitted changes on top of `commit`."""
    reset_to(clone_dir, saved or commit)
    if saved:
        git(clone_dir, "reset", "--quiet", "--mixed", commit)


# what of a clone's git an agent must not change: commands in it would run as this program
_KEPT_GIT = ("config", "info", "hooks")


@dataclass(frozen=True)
class GitState:
    commit: str
    branch: str  # empty when HEAD is detached
    files: dict[str, bytes]  # the settings, exclusions and hooks in .git


def _git_files(folder: Path) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for top in _KEPT_GIT:
        path = folder / top
        files = [path] if path.is_file() else path.rglob("*") if path.is_dir() else []
        found |= {f.relative_to(folder).as_posix(): f.read_bytes() for f in files if f.is_file()}
    return found


def git_state(clone_dir: Path) -> GitState:
    _guard(clone_dir)
    branch = git(clone_dir, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    return GitState(head(clone_dir), branch, _git_files(clone_dir / ".git"))


def put_back(clone_dir: Path, before: GitState) -> list[str]:
    """Undo what was done to the git of a clone: settings, hooks, branch and commits.

    Returns what was undone. The files of the clone stay as they are.
    """
    _guard(clone_dir)
    folder, undone = clone_dir / ".git", []
    now = _git_files(folder)
    if changed := {n for n in {*now, *before.files} if now.get(n) != before.files.get(n)}:
        for name in changed:
            if name in before.files:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(before.files[name])
            else:
                (folder / name).unlink()
        undone.append(f"changes to git ({', '.join(sorted(changed))})")
    branch = git(clone_dir, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    if before.branch and branch != before.branch:
        git(clone_dir, "symbolic-ref", "HEAD", before.branch)
        undone.append("a switch of branch")
    if head(clone_dir) != before.commit:
        git(clone_dir, "reset", "--quiet", "--mixed", before.commit)
        undone.append("commits")
    return undone


def changed_files(clone_dir: Path, since: str) -> dict[str, str]:
    """Path to status (A, M or D) for everything that differs from `since`, untracked included."""
    changes = {}
    for line in _lines(clone_dir, "diff", "--name-status", "--no-renames", since):
        status, path = line.split("\t", 1)
        changes[path] = status[0]
    for path in _lines(clone_dir, "ls-files", "--others", "--exclude-standard"):
        changes[path] = "A"
    return changes


def _add_all(clone_dir: Path, *options: str) -> None:
    # git refuses to add a file an agent wrote into the history folder, which the clone excludes
    git(clone_dir, "add", "--all", *options, "--", ".", NOT_HISTORY)


def diff(clone_dir: Path, since: str, exclude: list[str]) -> str:
    _add_all(clone_dir, "--intent-to-add")
    left_out = [f":(exclude){path}" for path in exclude]
    return git(clone_dir, "diff", since, "--", ".", *left_out).stdout


def changed_lines(
    clone_dir: Path, since: str, exclude: list[str]
) -> dict[str, tuple[list[str], list[str]]]:
    """For every file that differs from `since`: the lines that were added and those removed."""
    _add_all(clone_dir, "--intent-to-add")
    left_out = [f":(exclude){path}" for path in exclude]
    text = git(
        clone_dir,
        # your own git settings must not change the shape of the diff
        *("-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false"),
        *("diff", "-U0", "--no-color", "--no-renames", "--no-ext-diff", "--no-textconv"),
        since,
        "--",
        ".",
        *left_out,
    ).stdout
    found: dict[str, tuple[list[str], list[str]]] = {}
    path, in_hunk = "", False
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            path, in_hunk = line.rsplit(" b/", 1)[-1], False
            found[path] = ([], [])
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line[:1] in "+-" and line:
            found[path][0 if line[0] == "+" else 1].append(line[1:].rstrip("\r"))
    return found


def file_at(clone_dir: Path, commit: str, path: str) -> str | None:
    """The file as it was in a commit, or None when it was not there."""
    result = git(clone_dir, "show", f"{commit}:{path}", check=False)
    return result.stdout if result.returncode == 0 else None


def files_at(clone_dir: Path, commit: str) -> list[str]:
    return _lines(clone_dir, "ls-tree", "-r", "--name-only", commit)


def all_files(clone_dir: Path) -> list[str]:
    """Every file of the clone that is or would be committed."""
    return _lines(clone_dir, "ls-files", "--cached", "--others", "--exclude-standard")


def write_patch(clone_dir: Path, since: str, exclude: str, target: Path) -> None:
    """Everything that differs from `since`, as a patch `git apply` accepts, byte for byte."""
    _guard(clone_dir)
    _add_all(clone_dir, "--intent-to-add")
    paths = [".", NOT_HISTORY, *([f":(exclude){exclude}"] if exclude else [])]
    git(
        clone_dir,
        # your own git settings must not change the shape of the patch
        *("-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false"),
        *("diff", "--binary", "--no-color", "--no-ext-diff", "--no-textconv"),
        f"--output={target}",
        since,
        "--",
        *paths,
    )


def drop_noise(clone_dir: Path, keep: Collection[str], since: str) -> None:
    """Undo files that checks created or touched after the agent's turn."""
    _guard(clone_dir)
    for path, status in changed_files(clone_dir, since).items():
        if path in keep:
            continue
        if status == "A":
            (clone_dir / path).unlink(missing_ok=True)
        else:
            git(clone_dir, "checkout", "--quiet", since, "--", path)


def absorb_setup_changes(clone_dir: Path) -> list[str]:
    """Keep whatever `setup` produced out of the feature. Returns the affected paths."""
    _guard(clone_dir)
    modified = _lines(clone_dir, "diff", "--name-only")
    if modified:
        git(clone_dir, "checkout", "--quiet", "--", *modified)
    untracked = _lines(clone_dir, "ls-files", "--others", "--exclude-standard")
    _exclude(clone_dir, [_pattern(path) for path in untracked])
    return modified + untracked


def _pattern(path: str) -> str:
    """The line of an exclude file that means this path and no other."""
    return "/" + re.sub(r"([*?\[\\])", r"\\\1", path)


def copy_untracked(source: Path, clone_dir: Path, names: Sequence[str]) -> list[str]:
    """Copy files that git does not have into the clone, where they are never committed.

    Returns the names that were refused: they are not files inside the repository.
    """
    _guard(clone_dir)
    root = source.resolve()
    refused = []
    for name in names:
        path = PurePosixPath(name.replace("\\", "/"))
        parts = [part.lower() for part in path.parts]
        inside = not path.is_absolute() and ".." not in parts and ".git" not in parts
        inside = inside and not any(":" in part for part in parts)
        original = root / path
        if not (inside and original.is_file() and original.resolve().is_relative_to(root)):
            refused.append(name)
        elif not (clone_dir / path).exists():  # a tracked file is there already
            (clone_dir / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, clone_dir / path)
            _exclude(clone_dir, [_pattern(path.as_posix())])
    return refused


def commit_all(clone_dir: Path, message: str) -> bool:
    """Commit everything. Only the orchestrator commits, and repository hooks do not run."""
    _add_all(clone_dir)
    if git(clone_dir, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    git(clone_dir, "commit", "--quiet", "--no-verify", "-m", message)
    return True


# --- your repository ---


def spec_numbers(repo: Path) -> set[int]:
    """Numbers already used in docs/specs on any branch and in the working tree."""
    paths: list[str] = []
    for ref in _lines(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes"):
        result = git(repo, "ls-tree", "-d", "--name-only", ref, "docs/specs/", check=False)
        paths += result.stdout.splitlines()
    specs = repo / "docs" / "specs"
    if specs.is_dir():
        paths += [f"docs/specs/{entry.name}" for entry in specs.iterdir() if entry.is_dir()]
    matches = (re.match(r"docs/specs/(\d+)-", path) for path in paths)
    return {int(match.group(1)) for match in matches if match}


def _branch_commit(repo: Path, name: str) -> str:
    result = git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{name}", check=False)
    return result.stdout.strip()


def free_branch(repo: Path, branch: str) -> str:
    """The branch name to deliver under: `branch`, or `branch-2`, `branch-3` if it is taken."""
    name, number = branch, 2
    while _branch_commit(repo, name):
        name, number = f"{branch}-{number}", number + 1
    return name


def _why_no_commit(repo: Path, folder: str) -> str:
    """Why your repository cannot take a commit of ours right now, or an empty string."""
    if git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode != 0:
        return "the repository has no commits yet"
    for marker, operation in OPERATIONS:
        if (repo / git(repo, "rev-parse", "--git-path", marker).stdout.strip()).exists():
            return f"{operation} is in progress"
    if git(repo, "symbolic-ref", "-q", "HEAD", check=False).returncode != 0:
        return "no branch is checked out (detached HEAD)"
    if git(repo, "check-ignore", "-q", f"{folder}/history.md", check=False).returncode == 0:
        return f".gitignore ignores {HISTORY_DIR}"
    return ""


def commit_folder(repo: Path, folder: str, message: str) -> str:
    """Commit one folder of your repository, on the branch you are on.

    Returns why nothing was committed, or an empty string. Your other changes, staged or not,
    stay as they are, and no hook of yours runs.
    """
    if reason := _why_no_commit(repo, folder):
        return reason
    options = ["-c", "core.hooksPath=/dev/null"]
    if not git(repo, "config", "user.name", check=False).stdout.strip():
        options += ["-c", "user.name=agent-dev"]
    if not git(repo, "config", "user.email", check=False).stdout.strip():
        options += ["-c", "user.email=agent-dev@localhost"]

    added = git(repo, "add", "--", folder, check=False)
    if added.returncode != 0:
        return f"git add failed: {added.stderr.strip()}"
    if git(repo, "diff", "--cached", "--quiet", "--", folder, check=False).returncode == 0:
        return ""  # committed already, by an earlier attempt or by you
    commit = [*options, "commit", "--quiet", "--no-verify", "-m", message, "--", folder]
    result = git(repo, *commit, check=False)
    if result.returncode != 0:
        git(repo, "reset", "--quiet", "--", folder, check=False)  # leave your index as it was
        return f"git commit failed: {result.stderr.strip()}"
    return ""


def fetch_branch(repo: Path, clone_dir: Path, branch: str, name: str) -> None:
    """Add the finished branch to your repository. Your working tree is not touched."""
    if _branch_commit(repo, name) == head(clone_dir):
        return  # done by an earlier, interrupted attempt
    refspec = f"refs/heads/{branch}:refs/heads/{name}"
    git(repo, "fetch", "--quiet", "--no-tags", str(clone_dir), refspec)
