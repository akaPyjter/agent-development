"""PRODUCT.md, DESIGN.md and SPEC.md. What they share with the knowledge base is tested there."""

import pytest

from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext
from agent_dev.target import project_files
from agent_dev.target.evidence import address, addresses
from agent_dev.target.profile import load_profile
from agent_dev.target.project_files import (
    DESIGN,
    PRODUCT,
    SPEC,
    DesignChange,
    ProductChange,
    SpecChange,
)

CODE = 'STYLE = "color: #777"\n\ndef home():\n    return render(store.all())\n'


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "app.py").write_text(CODE, encoding="utf-8")
    return tmp_path


def item(text, action="add", **values):
    values.setdefault("section", "backlog" if action == "add" else None)
    return ProductChange(action=action, text=text, why="w", **values)


def look(text, action="add", **values):
    values.setdefault("section", "colors" if action == "add" else None)
    return DesignChange(action=action, text=text, why="w", **values)


def behaviour(text, area="Task list", **values):
    defaults = {"file": "app.py", "quote": "return render(store.all())"}
    return SpecChange(action="add", section=area, text=text, why="w", **{**defaults, **values})


def written(repo, entry_file):
    return entry_file.find(repo).read_text(encoding="utf-8")


def texts(repo, entry_file):
    return [entry.text for entry in entry_file.read(repo)]


def test_a_new_file_has_its_sections_in_order_and_every_source(repo):
    pages = {address("https://example.com/guide")}
    changes = [
        item("Show how many are left.", url="https://example.com/guide", source="web", quote="q"),
        item("A list for one person.", section="goal", source="user", quote="only for me"),
        item("Accounts.", section="not_planned"),
    ]
    report = PRODUCT.update(repo, changes, "It is only for me.", pages)
    assert report.created and report.file == "PRODUCT.md" and not report.refused
    text = written(repo, PRODUCT)
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == ["## Goal", "## Backlog", "## Not planned", "## Notes"]
    for source in ("Source: https://example.com/guide, 20", "Source: user, 20"):
        assert source in text
    assert "Source: proposed by the Product Owner, 20" in text


def test_areas_of_the_specification_are_named_freely(repo):
    SPEC.update(repo, [behaviour("Every task is listed.")])
    more = [behaviour("A signal is old after a day.", "# Signals "), behaviour("Newest last.")]
    SPEC.update(repo, more)
    text = written(repo, SPEC)
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == ["## Task list", "## Signals", "## Notes"]
    assert [entry.section for entry in SPEC.read(repo)] == ["Task list", "Task list", "Signals"]
    assert "names no section" in SPEC.update(repo, [behaviour("x", "Notes")]).refused[0]


def test_a_source_of_the_web_must_have_been_seen(repo):
    page = item("Follow this.", source="web", quote="q", url="https://made.up/page")
    refused = PRODUCT.update(repo, [page], "", {address("https://example.com")}).refused
    assert refused == ["add Follow this.: nobody saw the page https://made.up/page"]
    assert PRODUCT.find(repo) is None


def test_the_backlog_is_reordered_without_touching_words_and_sources(repo):
    PRODUCT.update(repo, [item("First."), item("Second."), item("Third.")])
    moved = [item("", "update", id="P-3", before="P-1")]
    assert PRODUCT.update(repo, moved).applied == ["moved P-3 to Backlog, before P-1"]
    assert texts(repo, PRODUCT) == ["Third.", "First.", "Second."]
    PRODUCT.update(repo, [item("Between.", before="P-1")])
    assert texts(repo, PRODUCT) == ["Third.", "Between.", "First.", "Second."]
    PRODUCT.update(repo, [item("", "update", id="P-2", section="not_planned")])
    assert texts(repo, PRODUCT) == ["Third.", "Between.", "First.", "Second."]
    assert [e.section for e in PRODUCT.read(repo)] == ["Backlog"] * 3 + ["Not planned"]
    assert "\n\n\n" not in written(repo, PRODUCT)


def test_only_a_proposal_changes_its_section_without_a_source(repo):
    """In PRODUCT.md the section is what an entry says: a goal, or something nobody wants."""
    goal = item("Only for one person.", section="goal", source="user", quote="only for me")
    PRODUCT.update(repo, [goal, item("Accounts.")], "only for me")
    away = item("", "update", id="P-1", section="not_planned")
    assert "has a source" in PRODUCT.update(repo, [away]).refused[0]
    assert PRODUCT.update(repo, [item("", "update", id="P-2", section="not_planned")]).applied

    said = away.model_copy(update={"source": "user", "quote": "for my team"})
    assert "did not say" in PRODUCT.update(repo, [said], "only for me").refused[0]
    report = PRODUCT.update(repo, [said], "from now on it is for my team")
    assert report.applied == ["moved P-1 to Not planned"]
    text = written(repo, PRODUCT)  # what proved the move is the source now
    assert "**P-1** Only for one person.\n  Source: user, 20" in text
    assert '"for my team"' in text and "only for me" not in text


def test_a_proposal_never_replaces_a_proven_fact_but_may_be_withdrawn(repo):
    proven = item("Titles stay.", source="user", quote="keep titles")
    PRODUCT.update(repo, [proven, item("An idea.")], "keep titles")
    overwrite = item("Titles go.", "update", id="P-1")
    assert "has a source" in PRODUCT.update(repo, [overwrite]).refused[0]
    assert "has a source" in PRODUCT.update(repo, [item("", "remove", id="P-1")]).refused[0]
    assert PRODUCT.update(repo, [item("", "remove", id="P-2")]).applied


def test_what_the_user_decided_may_change_what_the_code_shows(repo):
    def rule(action, text, **values):
        return DesignChange(action=action, text=text, why="w", **values)

    today = rule("add", "Text is grey.", section="colors", file="app.py", quote="color: #777")
    DESIGN.update(repo, [today])
    tomorrow = rule("update", "Text is dark.", id="D-1", source="own")
    assert "has a source" in DESIGN.update(repo, [tomorrow]).refused[0]

    report = DESIGN.update(repo, [tomorrow], decided="the user chose it")
    assert report.applied == ["changed D-1: Text is dark."]
    assert "Source: the user chose it, 20" in written(repo, DESIGN)
    again = rule("update", "Text is blue.", id="D-1", source="own")  # not a proposal any more
    assert "has a source" in DESIGN.update(repo, [again]).refused[0]
    gone = rule("update", "x", id="D-9")
    assert "no such entry" in DESIGN.update(repo, [gone], decided="the user chose it").refused[0]


def test_an_entry_has_the_number_that_its_author_counts_on(repo):
    grey = {"file": "app.py", "quote": "color: #777"}
    changes = [
        look("Links are green.", file="app.py", quote="color: green"),
        look("Text is grey.", **grey),
        look("Buttons are round.", source="own"),
        look("Notes are grey.", **grey),
    ]
    report = DESIGN.update(repo, changes, plans="docs/specs/001-x")
    assert [entry.id for entry in DESIGN.read(repo)] == ["D-2", "D-4"]
    assert len(report.refused) == 2
    # what follows from it meets the entry it means, or none
    later = [
        look("Links are blue.", "update", id="D-1"),
        look("Notes are blue.", "update", id="D-4"),
    ]
    report = DESIGN.update(repo, later, decided="the user chose it")
    assert report.refused == ["update D-1: there is no such entry"]
    assert texts(repo, DESIGN) == ["Text is grey.", "Notes are blue."]


def test_a_change_never_meets_an_entry_that_was_added_just_now(repo):
    SPEC.update(repo, [behaviour("First."), behaviour("Second.")])
    proof = {"file": "app.py", "quote": "def home():", "why": "w"}
    SPEC.update(repo, [SpecChange(action="remove", id="S-2", **proof)])
    late = SpecChange(action="update", id="S-2", text="Second, in other words.", **proof)
    report = SPEC.update(repo, [behaviour("Third."), late])
    assert report.refused == ["update S-2: there is no such entry"]
    assert texts(repo, SPEC) == ["First.", "Third."]


def test_a_plan_does_not_show_how_the_application_is_today(repo):
    plans = "docs/specs/001-sort"
    story = repo / plans / "02-story.md"
    story.parent.mkdir(parents=True)
    story.write_text("Tasks are sorted.", encoding="utf-8")
    planned = behaviour("Tasks are sorted.", file=f"{plans}/02-story.md", quote="Tasks are sorted.")
    assert "not how it is today" in SPEC.update(repo, [planned], plans=plans).refused[0]
    assert SPEC.update(repo, [behaviour("Every task is listed.")], plans=plans).applied

    page = {"source": "web", "url": "https://example.com", "quote": "q"}
    seen = {address("https://example.com")}
    for change in (look("Blue.", **page), look("Blue.", source="own")):
        refused = DESIGN.update(repo, [change], "", seen, plans=plans).refused
        assert "only the code or the user can say" in refused[0]


def test_nothing_in_a_code_block_is_a_heading_or_an_entry(repo):
    block = ["```bash", "# list them", "curl localhost", "## Notes", "- **S-7** Example.", "```"]
    own = ["# Spec", "", "## Task list", "", "Try it:", "", *block, "", "## Notes", ""]
    (repo / "SPEC.md").write_text("\n".join(own), encoding="utf-8", newline="\n")
    assert SPEC.read(repo) == []
    SPEC.update(repo, [behaviour("Every task is listed.")])
    entry = [
        "- **S-1** Every task is listed.",
        '  Source: `app.py`, "return render(store.all())"',
    ]
    assert written(repo, SPEC).split("\n") == [*own[:-3], "", *entry, *own[-3:]]


def test_a_code_block_that_is_never_closed_hides_no_entry(repo):
    text = "# Spec\n\n```\nforgotten\n\n## Task list\n\n- **S-4** Every task is listed.\n"
    (repo / "SPEC.md").write_text(text, encoding="utf-8")
    assert [entry.id for entry in SPEC.read(repo)] == ["S-4"]


def test_the_program_removes_what_is_done(repo):
    PRODUCT.update(repo, [item("Filter the list."), item("Search.")])
    assert PRODUCT.drop(repo, "P-1", "delivered").applied
    assert texts(repo, PRODUCT) == ["Search."]
    assert PRODUCT.drop(repo, "P-1", "delivered").refused


def test_the_right_entry_goes_below_a_note_of_an_old_editor(repo):
    """A single carriage return ends no line here."""
    PRODUCT.update(repo, [item("Filter the list."), item("Search.")])
    path, note = PRODUCT.find(repo), b"my note\rfrom an old editor"
    path.write_bytes(path.read_bytes().replace(b"# Product\n", b"# Product\n\n" + note + b"\n"))
    assert PRODUCT.drop(repo, "P-1", "delivered").applied
    assert texts(repo, PRODUCT) == ["Search."] and note in path.read_bytes()


def test_what_is_done_stays_in_a_file_that_is_not_utf8(repo):
    PRODUCT.update(repo, [item("Filter the list.")])
    path = PRODUCT.find(repo)
    before = path.read_bytes() + "Dodać później eksport\n".encode("cp1250")
    path.write_bytes(before)
    report = PRODUCT.drop(repo, "P-1", "delivered")
    assert report.refused == ["remove P-1: PRODUCT.md is not UTF-8 text"]
    assert path.read_bytes() == before


def test_a_new_file_gets_its_foundation_and_no_more(repo, monkeypatch):
    monkeypatch.setattr(DESIGN, "max_new", 2)
    facts = [
        DesignChange(
            action="add", section="colors", text=f"Grey {n}.", file="app.py", quote="#777", why="w"
        )
        for n in range(3)
    ]
    report = DESIGN.update(repo, facts)
    assert len(report.applied) == 2 and "at most 2 entries" in report.refused[0]
    assert len(DESIGN.update(repo, facts[2:]).applied) == 1  # only at its creation


def test_the_agents_are_pointed_to_the_files_that_exist(repo):
    assert project_files.pointers(repo, ("product", "design", "spec")) == []
    SPEC.update(repo, [behaviour("Every task is listed.")])
    (only,) = project_files.pointers(repo, ("product", "spec"))
    assert only.startswith("`SPEC.md` says how the application behaves")
    assert project_files.pointers(repo, ("design",)) == []
    state = project_files.state(repo)
    assert "There is no PRODUCT.md yet." in state and "`SPEC.md` has 1 of at most 100" in state


@pytest.mark.parametrize("path", ["PRODUCT.md", "design.MD", "SPEC.md"])
def test_the_developer_may_not_write_them(path):
    from agent_dev.agents.roles import ROLES
    from agent_dev.target.profile import Profile

    assert project_files.is_project_file(path)
    assert not ROLES["developer"].may_write(path, "docs/specs/001-x", Profile())


def test_the_standards_may_be_kept_under_another_name(tmp_path):
    (tmp_path / "Conventions.md").write_text("# C\n", encoding="utf-8")
    assert project_files.STANDARDS.find(tmp_path).name == "Conventions.md"
    (tmp_path / "CODE_STANDARDS.md").write_text("# C\n", encoding="utf-8")
    assert project_files.STANDARDS.find(tmp_path).name == "CODE_STANDARDS.md"  # its own name wins
    assert project_files.is_project_file("coding_standards.md")


def test_the_developer_is_told_that_they_are_not_its_own(at_story):
    clone = at_story.store.clone_dir(at_story.id)
    ctx = StageContext(at_story.run, at_story.store, load_profile(clone))
    task = STAGES["development"].task(ctx)
    for name in ("KNOWLEDGE_BASE.md", "PRODUCT.md", "DESIGN.md", "SPEC.md"):
        assert f"`{name}`" in task and name in STAGES["development"].prompt()


def test_addresses_are_compared_as_one_form():
    same = ["https://Example.com/a/", "http://example.com/a#part", "https://example.com/a"]
    assert {address(url) for url in same} == {"example.com/a"}
    assert address("https://example.com/a?x=1") != address("https://example.com/a?x=2")
    assert address("example.com/a") == address("https://a b.com") == address("file:///x") == ""
    text = "See [it](https://a.com/x_(y)), and https://b.com/z."
    assert addresses(text) == {"a.com/x_(y)", "b.com/z"}
    # a browser shows the first and sends the second
    assert address("https://a.com/Łódź?q=ż") == address(
        "https://a.com/%C5%81%C3%B3d%C5%BA?q=%C5%BC"
    )


@pytest.mark.parametrize("quoted", ["„{}”", "“{}”", "‘{}’", "«{}»", "‹{}›", '"{}"', "({})", "{}…"])
def test_the_marks_around_an_address_do_not_belong_to_it(quoted):
    text = f"Like {quoted.format('https://a.com/guide')} please"
    assert addresses(text) == {"a.com/guide"}
