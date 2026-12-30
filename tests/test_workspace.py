import pytest

from agent_dev.target.workspace import (
    GitError,
    changed_files,
    commit_all,
    git,
    head,
    restore,
    snapshot,
)


@pytest.fixture
def clone(tmp_path):
    folder = tmp_path / "runs" / "1" / "repo"
    folder.mkdir(parents=True)
    git(folder, "init", "--quiet", "--initial-branch", "main")
    git(folder, "config", "user.name", "t")
    git(folder, "config", "user.email", "t@localhost")
    (folder / "kept.txt").write_text("one", encoding="utf-8")
    (folder / "gone.txt").write_text("one", encoding="utf-8")
    commit_all(folder, "first")
    return folder


def test_a_snapshot_brings_back_new_changed_and_deleted_files(clone):
    start = head(clone)
    (clone / "kept.txt").write_text("two", encoding="utf-8")
    (clone / "gone.txt").unlink()
    (clone / "new.txt").write_text("new", encoding="utf-8")
    saved = snapshot(clone)
    assert head(clone) == start  # it is on no branch

    (clone / "kept.txt").write_text("three", encoding="utf-8")
    (clone / "later.txt").write_text("a call that did not finish", encoding="utf-8")
    restore(clone, start, saved)
    assert head(clone) == start
    assert changed_files(clone, start) == {"kept.txt": "M", "gone.txt": "D", "new.txt": "A"}
    assert (clone / "kept.txt").read_text("utf-8") == "two"

    restore(clone, start, None)
    assert changed_files(clone, start) == {}


def test_only_the_clone_of_a_run_can_be_reset(tmp_path):
    with pytest.raises(GitError, match="not a run clone"):
        restore(tmp_path, "HEAD", None)
    with pytest.raises(GitError, match="not a run clone"):
        snapshot(tmp_path)
