"""The Product Owner's turn: what gate B2 asks for, the two looks, and the files it keeps."""

from dataclasses import replace

import pytest

from agent_dev.agents.runner import AgentResult
from agent_dev.core import engine
from agent_dev.core.models import Status, Step
from agent_dev.core.store import Store
from agent_dev.stages import STAGES
from agent_dev.stages.story.contract import Source, SpecLine, Story
from agent_dev.target.project_files import DESIGN, SPEC, DesignChange, SpecChange
from agent_dev.target.workspace import git

REFRESHED = "border-radius: 999px"  # only the refreshed mockup has it


def on_branch(run, path):
    return git(run.repo, "show", f"{run.delivered_branch}:{path}").stdout


def clone_file(drive, path):
    return (drive.store.clone_dir(drive.id) / path).read_text(encoding="utf-8")


def mockups(drive):
    folder = drive.store.clone_dir(drive.id) / drive.run.spec_dir / "mockups"
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def commit_file(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", name)
    git(repo, "commit", "--quiet", "-m", f"Add {name}")


def story_of(drive, change):
    """The prepared story, changed by `change`."""

    def answer(request):
        result = drive.script.simulated.run(request)
        story = result.output.model_copy(deep=True)
        change(story, request)
        return result.__class__(story, session_id=result.session_id, pages=result.pages)

    return answer


def files_of(drive, change):
    """The prepared changes to the project files, changed by `change`."""

    def answer(request):
        result = drive.script.simulated.run(request)
        proposed = result.output.model_copy(deep=True)
        change(proposed, request.spec_dir)
        return replace(result, output=proposed)

    return answer


def entries(drive, entry_file):
    return {e.id: e.text for e in entry_file.read(drive.store.clone_dir(drive.id))}


def failed_checks(drive, change, settings):
    settings(MAX_GATE_FIXES="0")
    drive.script.instead["product_owner"] = [story_of(drive, change)]
    run = drive.advance()
    assert (run.question.kind, run.step) == ("gate", Step.STORY)
    return [check.name for check in run.latest_gate("story").failures]


def write_into_mockup(request, html):
    path = request.cwd / request.spec_dir / "mockups" / "current" / "filter-bar.html"
    path.write_text(path.read_text(encoding="utf-8") + html, encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "check"),
    [
        (
            lambda s, r: setattr(s.criteria[0], "then", "The list shows up quickly."),
            "criteria can be checked",
        ),
        (
            lambda s, r: setattr(s.ui_elements[0], "testid", ""),
            "every UI element has a data-testid",
        ),
        (
            lambda s, r: setattr(s.ui_elements[0], "testid", "nowhere"),
            "every data-testid is in its mockups",
        ),
        (lambda s, r: s.mockups.append("a/list.html"), "mockups are listed by their file names"),
        (lambda s, r: s.mockups.append("list.html"), "mockup files exist"),
        (lambda s, r: setattr(s, "refreshed", None), "describes the refreshed look"),
        (lambda s, r: setattr(s, "spec", []), "says how the application behaves afterwards"),
        (
            lambda s, r: s.spec.append(SpecLine(area="A", text="T.", criteria=["AC-99"])),
            "says how the application behaves afterwards",
        ),
        (
            lambda s, r: setattr(s.spec[0], "area", "Notes"),
            "every line for SPEC.md names its area",
        ),
        (
            lambda s, r: setattr(s.spec[0], "replaces", "S-99"),
            "replaces only what SPEC.md holds",
        ),
        (lambda s, r: setattr(s, "backlog_item", "P-99"), "builds a backlog entry that exists"),
        (
            lambda s, r: s.sources.append(Source(url="https://made.up/page", takeaway="t")),
            "every source was seen",
        ),
        (
            lambda s, r: write_into_mockup(r, "<script>go()</script>"),
            "mockups show everything by themselves",
        ),
        (
            lambda s, r: write_into_mockup(r, '<img src="https://example.org/logo.png">'),
            "mockups show everything by themselves",
        ),
    ],
)
def test_gate_b2_turns_down_a_story_that_cannot_be_built_from(at_story, settings, change, check):
    assert failed_checks(at_story, change, settings) == [check]


def test_a_made_up_source_stays_unknown_however_often_it_is_repeated(at_story, settings):
    settings(MAX_GATE_FIXES="1")
    drive, page = at_story, Source(url="https://made.up/page", takeaway="t")
    made_up = story_of(drive, lambda s, r: s.sources.append(page))
    drive.script.instead["product_owner"] = [made_up] * 4
    assert drive.advance().question.kind == "gate"
    run = drive.decide("retry", "Look at https://example.org/guide")
    assert [c.name for c in run.latest_gate("story").failures] == ["every source was seen"]

    first, *later = drive.script.asked("product_owner")
    assert len(later) == 3 and all(page.url in request.task for request in later)
    assert not any("made.up/page" in request.pages for request in later)
    assert "example.org/guide" in later[-1].pages  # you named that one


def test_a_mockup_may_hold_its_own_pictures_and_link_to_nothing(at_story):
    picture = """<link rel="icon" href="data:,"><img src="data:image/png;base64,AAAA">
        <a href="#top" style="background: url(&quot;data:image/png;base64,AAAA&quot;)">top</a>"""
    drive = at_story
    drive.script.instead["product_owner"] = [
        story_of(drive, lambda s, r: write_into_mockup(r, picture))
    ]
    run = drive.advance()
    assert run.step == Step.APPROVAL and all(gate.passed for gate in run.gates)


def test_a_wrong_list_of_mockups_costs_no_mockup(at_story):
    drive, right = at_story, []

    def with_folders(story, request):
        right.append(story.model_copy(deep=True))
        story.mockups = ["current/filter-bar.html", "refreshed/filter-bar.html"]

    # the second time the author corrects the list and writes no file
    drive.script.instead["product_owner"] = [
        story_of(drive, with_folders),
        lambda request: AgentResult(right[0], session_id="s"),
    ]
    assert drive.advance().step == Step.APPROVAL
    again = drive.script.asked("product_owner")[1].task
    assert "current/filter-bar.html, refreshed/filter-bar.html (the file name alone" in again
    assert len([name for name in mockups(drive) if name.endswith(".html")]) == 2


def test_a_version_without_mockups_leaves_none_of_the_last_one(at_story, settings):
    settings(ANALYST_CHALLENGE_MODE="off")  # an answer would replace the story
    drive = at_story
    drive.advance()

    def without(story, request):
        story.mockups, story.ui_elements, story.refreshed = [], [], None

    drive.script.instead["product_owner"] = [story_of(drive, without)]
    run = drive.decide("changes", "Only as a command, please")
    assert [option.action for option in run.question.options] == ["approve", "changes", "abandon"]
    assert mockups(drive) == []
    gone = "that the story does not list: current/filter-bar.html, refreshed/filter-bar.html"
    assert gone in drive.document("02-story.md")


def test_you_see_both_looks_and_the_chosen_one_becomes_the_mockup(at_story):
    drive = at_story
    run = drive.advance()
    assert [option.action for option in run.question.options] == [
        "approve",
        "approve_refreshed",
        "changes",
        "abandon",
    ]
    assert mockups(drive) == [
        "current",
        "current/filter-bar.html",
        "refreshed",
        "refreshed/filter-bar.html",
    ]
    document = drive.document("02-story.md")
    assert "(mockups/current/filter-bar.html)" in document
    assert "(mockups/refreshed/filter-bar.html)" in document
    assert "only if you choose the refreshed look" in document

    run = drive.decide("approve_refreshed")
    assert (run.look, run.step) == ("refreshed", Step.ACCEPTANCE)
    assert mockups(drive) == ["filter-bar.html"]
    assert REFRESHED in clone_file(drive, f"{run.spec_dir}/mockups/filter-bar.html")
    design = clone_file(drive, "DESIGN.md")
    assert "Filters are pills" in design
    # what the code showed until now changes too: you decided that by choosing the look
    assert "**D-3** A finished task is struck through in a darker grey" in design
    assert "Source: the user chose the refreshed look" in design
    document = drive.document("02-story.md")
    assert "in the refreshed look" in document and "(mockups/filter-bar.html)" in document


class Killed(BaseException):
    """The worker is gone, and wrote nothing more."""


@pytest.mark.parametrize("place", ["before its commit", "after its commit"])
def test_a_choice_that_is_cut_short_is_made_again(at_story, monkeypatch, place):
    drive = at_story
    drive.advance()
    commit, save = engine.commit_all, Store.save

    def cut_commit(clone, message):
        if "decision on story" in message:
            raise Killed
        return commit(clone, message)

    def cut_save(store, run):
        if run.step == Step.TECH_DESIGN:
            raise Killed
        save(store, run)

    with monkeypatch.context() as patch:
        patch.setattr(engine.Pipeline, "record", lambda self: None)
        if place == "before its commit":
            patch.setattr(engine, "commit_all", cut_commit)
        else:
            patch.setattr(Store, "save", cut_save)
        with pytest.raises(Killed):
            drive.decide("approve_refreshed")
    assert (drive.run.status, drive.run.step) == (Status.WAITING, Step.APPROVAL)

    run = drive.advance()
    assert (run.look, run.step) == ("refreshed", Step.ACCEPTANCE)
    assert [decision.action for decision in run.decisions] == ["approve_refreshed"]
    assert mockups(drive) == ["filter-bar.html"]
    assert REFRESHED in clone_file(drive, f"{run.spec_dir}/mockups/filter-bar.html")
    assert clone_file(drive, "DESIGN.md").count("Filters are pills") == 1
    document = drive.document("02-story.md")
    assert "added D-4 to Components: Filters are pills" in document
    assert "Left out" not in document


def test_a_decision_that_cannot_be_carried_out_is_tried_again(at_story, monkeypatch):
    drive = at_story
    drive.advance()
    question = drive.run.question
    with monkeypatch.context() as patch:

        def locked(self, ctx, iteration, look):
            raise PermissionError("a program has the file open")

        patch.setattr(type(STAGES["story"]), "settle", locked)
        run = drive.decide("approve_refreshed")
    assert (run.status, run.step, run.question) == (Status.FAILED, Step.APPROVAL, question)
    assert "a program has the file open" in run.message and run.decisions == []

    run = drive.advance()  # Try again
    assert (run.look, run.step) == ("refreshed", Step.ACCEPTANCE)
    assert [decision.action for decision in run.decisions] == ["approve_refreshed"]


def test_the_refreshed_look_changes_the_entry_it_names(at_story):
    """The prepared answer adds three entries, and its refreshed look changes D-3, the last one."""
    drive = at_story

    def one_is_wrong(proposed, spec_dir):
        proposed.design[0].quote = "font-family: Inter"

    drive.script.instead["files_story"] = [files_of(drive, one_is_wrong)]
    drive.advance()
    before = entries(drive, DESIGN)
    assert list(before) == ["D-2", "D-3"] and before["D-3"].startswith("A finished task")
    left_out = "All text uses the system font.: the quote is not in app.py"
    assert left_out in drive.document("02-story.md")

    drive.decide("approve_refreshed")
    after = entries(drive, DESIGN)
    assert after["D-2"] == before["D-2"]
    assert after["D-3"].startswith("A finished task is struck through in a darker grey")
    document = drive.document("02-story.md")
    assert "changed D-3" in document and left_out in document  # you still see what is missing


def test_the_story_does_not_prove_what_the_application_does_today(at_story):
    drive, behaviour = at_story, "The chosen filter is bold and underlined."

    def cites_itself(proposed, spec_dir):
        mockup = f"{spec_dir}/mockups/refreshed/filter-bar.html"
        pills = {"text": "Filters are pills.", "file": mockup, "quote": REFRESHED}
        bold = {"text": behaviour, "file": f"{spec_dir}/02-story.md", "quote": behaviour}
        proposed.design = [DesignChange(action="add", section="components", why="w", **pills)]
        proposed.spec = [SpecChange(action="add", section="Task list", why="w", **bold)]

    drive.script.instead["files_story"] = [files_of(drive, cites_itself)]
    assert drive.advance().step == Step.APPROVAL
    assert entries(drive, DESIGN) == entries(drive, SPEC) == {}
    assert drive.document("02-story.md").count("not how it is today") == 2


def test_the_look_of_today_changes_nothing_in_the_design(at_story):
    drive = at_story
    drive.advance()
    run = drive.decide("approve")
    assert run.look == "current"
    assert REFRESHED not in clone_file(drive, f"{run.spec_dir}/mockups/filter-bar.html")
    design = clone_file(drive, "DESIGN.md")
    assert "struck through and grey" in design and "pills" not in design
    history = drive.repo / ".agent-dev" / "history" / run.history_dir
    assert [p.name for p in (history / "mockups").rglob("*")] == ["filter-bar.html"]


def test_a_story_that_you_send_back_says_what_changed(at_story):
    drive = at_story
    drive.advance()
    run = drive.decide("changes", "Count the tasks per filter")
    assert run.step == Step.APPROVAL and run.iterations["story"] == 2
    again = drive.script.asked("product_owner")[-1]
    assert "Count the tasks per filter" in again.task and "Its sources" in again.task
    assert "www.w3.org/WAI/WCAG22/Understanding/focus-visible.html" in again.pages  # one of them
    document = drive.document("02-story.md")
    assert "Revised after your comment: Count the tasks per filter" in document
    assert "added P-1" in document  # written at version 1, approved with version 2
    assert drive.output("story-2", Story).sources  # seen in version 1, still named


def test_a_revision_without_a_word_on_what_changed_does_not_pass(at_story, settings):
    drive = at_story
    drive.advance()
    settings(MAX_GATE_FIXES="0")
    drive.script.instead["product_owner"] = [story_of(drive, lambda s, r: s.changes.clear())]
    run = drive.decide("changes", "Count the tasks per filter")
    assert [c.name for c in run.latest_gate("story").failures] == ["says what changed"]


def test_the_files_are_kept_and_the_specification_grows_with_passing_tests(start):
    drive = start("happy")
    drive.advance()
    spec = clone_file(drive, "SPEC.md")
    assert "lists every task in the order it was added" in spec  # what is there today
    assert "stands in place of the list" not in spec  # what the feature brings, not yet
    drive.decide("approve")
    run = drive.decide("accept")

    spec = on_branch(run, "SPEC.md")
    assert "stands in place of the list" in spec
    test = "test_ac_4_an_empty_result_shows_a_message"
    assert f'Source: `tests/acceptance/test_filter_tasks.py`, "{test}"' in spec
    assert "bold and underlined" not in spec  # AC-6 has a screenshot and no test
    delivery = on_branch(run, f"{run.spec_dir}/06-delivery.md")
    assert "no passing test for AC-6" in delivery and "added S-" in delivery
    assert "A todo list that stays easy to read" in on_branch(run, "PRODUCT.md")
    assert "system font" in on_branch(run, "DESIGN.md")
    assert git(run.repo, "status", "--porcelain").stdout == ""


def test_what_is_built_leaves_the_backlog(start, repo, settings):
    settings(ANALYST_CHALLENGE_MODE="off")  # an answer would replace the story
    commit_file(
        repo,
        "PRODUCT.md",
        "# Product\n\n## Backlog\n\n- **P-1** Filter tasks by status.\n"
        "  Source: proposed by the Product Owner, 2026-12-01\n",
    )
    drive = start("happy")
    drive.script.instead["product_owner"] = [
        story_of(drive, lambda s, r: setattr(s, "backlog_item", "P-1"))
    ]
    drive.advance()
    assert "Builds the backlog entry:** P-1" in drive.document("02-story.md")
    assert "**P-1**" in clone_file(drive, "PRODUCT.md")
    assert drive.decide("approve").step == Step.ACCEPTANCE
    assert "**P-1**" not in clone_file(drive, "PRODUCT.md")  # delivery takes it out
    run = drive.decide("accept")
    assert run.status == Status.DONE and "**P-1**" not in on_branch(run, "PRODUCT.md")
    delivery = on_branch(run, f"{run.spec_dir}/06-delivery.md")
    assert "removed P-1: Filter tasks by status." in delivery


def test_the_later_parts_of_a_split_idea_go_into_the_backlog(start):
    drive = start("parts")
    run = drive.advance()
    assert run.question.kind == "analysis"
    assert drive.decide("first_part").step == Step.APPROVAL
    product = clone_file(drive, "PRODUCT.md")
    backlog = product.split("## Backlog")[1].split("##")[0]
    for part in ("Search tasks by their text", "Sort tasks by title"):
        assert part in backlog
    assert "Show all, open or finished tasks" not in backlog  # that one is being built
    assert f'Source: `{run.spec_dir}/01-analysis.md`, "Sort tasks by title"' in product
