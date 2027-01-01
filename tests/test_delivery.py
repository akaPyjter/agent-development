"""What delivery writes into SPEC.md and takes out of the backlog. No agent has a part in it."""

import pytest

from agent_dev.core.models import Step
from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext
from agent_dev.stages.delivery.contract import DeliveryReport
from agent_dev.stages.qa.contract import Evidence
from agent_dev.stages.story.contract import SpecLine, Story
from agent_dev.target.profile import load_profile
from agent_dev.target.project_files import PRODUCT, SPEC
from agent_dev.target.workspace import commit_all, head

SPEC_MD = """# Specification

## Task list

- **S-1** Every task is listed.
  Source: `app.py`, "return render(store.all())"
- **S-2** A task can be marked as done.
  Source: `app.py`, "store.toggle(task_id)"

## Notes
"""
TESTS = {"AC-1": "test_ac_1_all", "AC-2": "test_ac_2_active", "AC-3": "test_ac_3_done"}


def line(text, criterion, replaces=""):
    return SpecLine(area="Task list", text=text, criteria=[criterion], replaces=replaces)


@pytest.fixture
def deliver(at_story):
    """`deliver(lines, spec=...)` is a delivery that has passed gate B7. `turn=2`: another one."""
    run, store = at_story.run, at_story.store
    clone = store.clone_dir(run.id)

    def write(lines, spec=SPEC_MD, backlog=b"", backlog_item="", turn=1, bugs=False):
        if turn == 1:
            (clone / "SPEC.md").write_text(spec, encoding="utf-8", newline="\n")
            if backlog:
                (clone / "PRODUCT.md").write_bytes(backlog)
            tests = "".join(f"def {name}(): ...\n" for name in TESTS.values())
            (clone / "tests" / "acceptance" / "test_new.py").write_text(tests, encoding="utf-8")
            commit_all(clone, "What the turns before left")
        story = Story(
            title="t",
            user_story="u",
            goal="g",
            in_scope=[],
            out_of_scope=[],
            criteria=[],
            spec=lines,
            backlog_item=backlog_item,
        )
        store.save_output(run.id, "story", 1, story)
        evidence = Evidence(tests={number: [name] for number, name in TESTS.items()})
        store.save_output(run.id, "evidence-qa", 1, evidence)
        run.iterations |= {"story": 1, "qa": 1}
        run.checkpoint, run.bugs_accepted = head(clone), bugs
        ctx = StageContext(run, store, load_profile(clone))
        STAGES["delivery"].keep(ctx, None, turn, None)
        commit_all(clone, "Delivered")
        report = store.load_output(run.id, "knowledge-delivery", turn, DeliveryReport)
        return clone, [reason for file in report.files for reason in file.refused]

    return write


def behaviour(clone):
    return {entry.id: entry.text for entry in SPEC.read(clone)}


def test_every_line_that_replaces_the_same_entry_is_kept(deliver):
    clone, refused = deliver(
        [
            line("All shows every task.", "AC-1", replaces="S-1"),
            line("Active shows the open tasks.", "AC-2", replaces="S-1"),
            line("Done shows the finished tasks.", "AC-3", replaces="S-1"),
        ]
    )
    assert refused == []
    assert behaviour(clone) == {
        "S-1": "All shows every task.",
        "S-2": "A task can be marked as done.",
        "S-3": "Active shows the open tasks.",
        "S-4": "Done shows the finished tasks.",
    }


def test_a_line_outlives_the_entry_that_it_replaces(deliver):
    """The Product Owner removed S-2 when it kept the files, and its number is free again."""
    without = SPEC_MD.partition("- **S-2**")[0] + "\n## Notes\n"
    lines = [
        line("All shows every task.", "AC-1"),
        line("Done shows the finished tasks.", "AC-3", replaces="S-2"),
    ]
    clone, refused = deliver(lines, spec=without)
    assert refused == []
    assert list(behaviour(clone).values()) == ["Every task is listed.", *(x.text for x in lines)]


def test_a_backlog_that_is_not_utf8_does_not_stop_the_delivery(deliver):
    text = "# Product\n\n## Backlog\n\n- **P-1** Filter the tasks.\n\n## Notes\n\nDodać eksport\n"
    backlog = text.encode("cp1250")
    lines = [line("All shows every task.", "AC-1")]
    clone, refused = deliver(lines, backlog=backlog, backlog_item="P-1")
    assert refused == ["remove P-1: PRODUCT.md is not UTF-8 text"]
    assert PRODUCT.find(clone).read_bytes() == backlog
    assert "All shows every task." in behaviour(clone).values()


def test_a_backlog_entry_is_open_again_when_the_next_delivery_has_bugs(deliver):
    lines = [line("All shows every task.", "AC-1")]
    product = b"# Product\n\n## Backlog\n\n- **P-1** Filter the tasks.\n\n## Notes\n"
    clone, _ = deliver(lines, backlog=product, backlog_item="P-1")
    assert PRODUCT.read(clone) == []
    deliver(lines, backlog_item="P-1", turn=2, bugs=True)
    assert PRODUCT.find(clone).read_bytes() == product
    assert list(behaviour(clone).values()).count("All shows every task.") == 1


def test_a_result_that_you_send_back_is_delivered_from_the_start(at_story):
    drive = at_story
    drive.advance()
    assert drive.decide("approve").step == Step.ACCEPTANCE
    clone = drive.store.clone_dir(drive.id)
    first = list(behaviour(clone).values())
    (message,) = [text for text in first if "stands in place of the list" in text]
    assert drive.document("06-delivery.md").count("added S-") == 3

    def otherwise(request):
        """QA begins afresh: its tests have other names, and AC-4 has only a screenshot now."""
        result = drive.script.simulated.run(request)
        path = request.cwd / "tests" / "acceptance" / "test_filter_tasks.py"
        text = path.read_text("utf-8").replace("def test_ac_4_", "def test_empty_")
        path.write_text(text.replace("def test_ac_", "def test_AC"), encoding="utf-8")
        by_criterion = {found.criterion: found for found in result.output.results}
        by_criterion["AC-4"].screenshot = by_criterion["AC-6"].screenshot
        return result

    drive.script.instead["qa"] = [otherwise]
    run = drive.decide("send_back", "Bigger buttons")
    assert (run.step, run.iterations["delivery"]) == (Step.ACCEPTANCE, 2)
    assert list(behaviour(clone).values()) == [text for text in first if text != message]
    # the sources are the tests of today
    assert not [entry for entry in SPEC.outdated(clone) if entry.file.startswith("tests/")]
    document = drive.document("06-delivery.md")
    assert f"{message}: no passing test for AC-4" in document
    assert document.count("added S-") == 2  # only what the last delivery wrote
