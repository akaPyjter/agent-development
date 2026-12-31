import pytest

from agent_dev.target import knowledge
from agent_dev.target.knowledge import KnowledgeChange

CODE = 'def add(title):\n    """A task needs a title."""\n    return title.strip()\n'


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "todos.py").write_text(CODE, encoding="utf-8")
    return tmp_path


def change(action="add", **values):
    defaults = {
        "section": "rules" if action == "add" else None,
        "text": "" if action == "remove" else "A task needs a title.",
        "file": "todos.py",
        "quote": "A task needs a title.",
        "why": "a later feature could add tasks without one",
    }
    return KnowledgeChange(action=action, **{**defaults, **values})


def written(repo):
    return knowledge.find(repo).read_text(encoding="utf-8")


def test_the_first_fact_creates_the_file(repo):
    report = knowledge.update(repo, [change()], "")
    assert report.created and not report.refused
    assert written(repo).endswith(
        "## Business rules\n\n"
        "- **K-1** A task needs a title.\n"
        '  Source: `todos.py`, "A task needs a title."\n\n'
        "## Notes\n"
    )


def test_nothing_is_created_without_a_proven_fact(repo):
    report = knowledge.update(repo, [change(quote="Tasks have a due date")], "")
    assert report.refused == ["add A task needs a title.: the quote is not in todos.py"]
    assert not report.created and knowledge.find(repo) is None


def test_sections_keep_their_order_and_entries_their_number(repo):
    knowledge.update(
        repo,
        [
            change(section="pitfalls", text="Spaces around a title disappear."),
            change(section="purpose", text="A list for one person."),
            change(section="pitfalls", text="An empty title is an error."),
        ],
        "",
    )
    text = written(repo)
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == ["## Purpose and users", "## Pitfalls", "## Notes"]
    assert [e.id for e in knowledge.entries(text)] == ["K-2", "K-1", "K-3"]
    assert "\n\n\n" not in text


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_only_the_named_entry_changes(repo, newline):
    own = newline.join(
        [
            "# Our notes",
            "",
            "Call Anna before a release.\x0c",
            "",
            "## business rules",
            "",
            "Written by hand, without a number.",
            "- **K-4** Titles are never longer than 80 characters.",
            "",
            "## Appendix",
            "- something else",
        ]
    )
    (repo / "KNOWLEDGE_BASE.MD").write_bytes(own.encode("utf-8"))
    knowledge.update(repo, [change("update", id="K-4"), change(text="Titles are stripped.")], "")
    result = knowledge.find(repo).read_bytes().decode("utf-8")
    assert result == newline.join(
        [
            "# Our notes",
            "",
            "Call Anna before a release.\x0c",
            "",
            "## business rules",
            "",
            "Written by hand, without a number.",
            "- **K-4** A task needs a title.",
            '  Source: `todos.py`, "A task needs a title."',
            "- **K-5** Titles are stripped.",
            '  Source: `todos.py`, "A task needs a title."',
            "",
            "## Appendix",
            "- something else",
            "",
        ]
    )
    assert [path.name for path in repo.iterdir() if path.suffix != ".py"] == ["KNOWLEDGE_BASE.MD"]


def test_an_entry_stays_under_a_heading_that_you_translated(repo):
    own = "# Baza\n\n## Zasady\n\n- **K-1** A title is needed.\n\n## Notes\n"
    (repo / "KNOWLEDGE_BASE.md").write_text(own, encoding="utf-8")
    assert knowledge.update(repo, [change("update", id="K-1", section="rules")], "").applied
    text = written(repo)
    assert "## Zasady\n\n- **K-1** A task needs a title." in text and "Business rules" not in text


def test_a_fact_from_the_user_needs_the_users_words(repo):
    said = change(source="user", file="", quote="only for me", text="One person uses the list.")
    assert knowledge.update(repo, [said], "").refused
    assert knowledge.update(repo, [said], "It is ONLY\nfor me.").refused  # words, not case
    assert knowledge.update(repo, [said], "It is only\nfor me.").applied
    assert "Source: user, 20" in written(repo)


def test_an_entry_goes_only_with_a_reason(repo):
    knowledge.update(repo, [change()], "")
    remove = change("remove", id="K-1", quote="anything", why="titles are optional now")
    assert knowledge.update(repo, [remove], "").refused  # its source still stands
    assert knowledge.outdated(repo) == []

    (repo / "todos.py").write_text("def add(title=None): ...\n", encoding="utf-8")
    assert [entry.id for entry in knowledge.outdated(repo)] == ["K-1"]
    assert "correct or remove each of them: K-1." in knowledge.state(repo)

    instead = change(text="A title may be missing.", quote="title=None")
    assert len(knowledge.update(repo, [remove, instead], "").applied) == 2
    text = written(repo)
    assert [entry.id for entry in knowledge.entries(text)] == ["K-2"]  # K-1 is not used again
    assert "\n\n\n" not in text


def test_unknown_double_and_surplus_entries_are_refused(repo, monkeypatch):
    knowledge.update(repo, [change()], "")
    assert "no such entry" in knowledge.update(repo, [change("update", id="K-9")], "").refused[0]
    assert "K-1 says the same" in knowledge.update(repo, [change()], "").refused[0]
    monkeypatch.setattr(knowledge.FILE, "max_entries", 1)
    assert "full" in knowledge.update(repo, [change(text="Another one.")], "").refused[0]


def test_a_source_path_is_kept_relative(repo):
    knowledge.update(repo, [change(file=f"{repo / 'todos.py'}:2")], "")
    assert "Source: `todos.py`" in written(repo)
    assert str(repo) not in written(repo)
    outside = repo.parent / "secret.txt"
    outside.write_text("A task needs a title.", encoding="utf-8")
    assert knowledge.update(repo, [change(file="../secret.txt", text="No.")], "").refused


def test_a_file_that_is_not_utf8_is_left_alone(repo):
    path = repo / "KNOWLEDGE_BASE.md"
    path.write_bytes("Zażółć".encode("cp1250"))
    assert knowledge.update(repo, [change()], "").refused
    assert path.read_bytes() == "Zażółć".encode("cp1250")
