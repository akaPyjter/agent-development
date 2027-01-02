"""What counts as proof of a criterion, for gate B6 and for SPEC.md."""

import pytest

from agent_dev.core.models import Step
from agent_dev.stages.qa.contract import Evidence
from agent_dev.target.commands import CaseResult, read_junit
from agent_dev.target.evidence import find_test, mentions
from agent_dev.target.workspace import git

# Its story counted from AC-1 as well. One name is also used by the tests of the new feature.
EARLIER = """
def test_ac_1_login_works():
    pass


def test_ac_4_an_empty_result_shows_a_message():
    pass


def test_ac_6_logout_works():
    pass
"""


@pytest.fixture
def drive(repo, start):
    """A run on a repository that has acceptance tests of an earlier feature."""
    path = repo / "tests" / "acceptance" / "test_a_login.py"
    path.write_text(EARLIER, encoding="utf-8", newline="\n")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "An earlier feature")
    drive = start("happy")
    assert drive.advance().step == Step.APPROVAL
    return drive


def test_the_tests_of_an_earlier_feature_prove_nothing(drive):
    run = drive.decide("approve")
    assert run.step == Step.ACCEPTANCE
    evidence = drive.output("evidence-qa-1", Evidence)
    assert evidence.tests["AC-1"] == ["test_ac_1_all_is_the_default_and_lists_every_task"]
    assert evidence.tests["AC-4"] == ["test_ac_4_an_empty_result_shows_a_message"]
    assert evidence.tests["AC-6"] == []  # it has a screenshot

    spec = (drive.store.clone_dir(drive.id) / "SPEC.md").read_text("utf-8")
    for test in (*evidence.tests["AC-1"], *evidence.tests["AC-4"]):
        assert f'Source: `tests/acceptance/test_filter_tasks.py`, "{test}"' in spec
    assert "test_a_login.py" not in spec and "bold and underlined" not in spec
    assert "no passing test for AC-6" in drive.document("06-delivery.md")


def test_qa_has_to_write_a_test_although_an_older_one_has_the_number(drive, settings):
    settings(MAX_GATE_FIXES="0")

    def without_ac_1(request):
        result = drive.script.simulated.run(request)
        path = request.cwd / "tests" / "acceptance" / "test_filter_tasks.py"
        text = path.read_text("utf-8").replace("test_ac_1_", "test_")
        path.write_text(text, encoding="utf-8", newline="\n")
        return result

    drive.script.instead["qa"] = [without_ac_1]
    run = drive.decide("approve")
    assert (run.question.kind, run.step) == ("gate", Step.QA)
    (failure,) = run.latest_gate("qa").failures
    assert failure.name == "every criterion has a new test or a screenshot"
    assert failure.detail == "AC-1"


def test_qa_has_to_write_a_test_for_every_protection(drive, settings):
    settings(MAX_GATE_FIXES="0")

    def without_sec_1(request):
        result = drive.script.simulated.run(request)
        path = request.cwd / "tests" / "acceptance" / "test_filter_tasks.py"
        text = path.read_text("utf-8").replace("test_sec_1_", "test_")
        path.write_text(text, encoding="utf-8", newline="\n")
        return result

    drive.script.instead["qa"] = [without_sec_1]
    run = drive.decide("approve")
    assert (run.question.kind, run.step) == ("gate", Step.QA)
    (failure,) = run.latest_gate("qa").failures
    assert (failure.name, failure.detail) == ("every protection has a new test", "SEC-1")


@pytest.mark.parametrize(
    ("classname", "name", "test"),
    [
        ("tests.test_login", "test_ac_1_opens", "tests.test_login test_ac_1_opens"),
        # another set of parameters, or an address that changes, does not make a new test
        ("tests.test_login", "test_ac_1_opens[/a b-[1]]", "tests.test_login test_ac_1_opens"),
        ("tests.test_filter", "test_ac_1_opens", "tests.test_filter test_ac_1_opens"),
        ("a.spec.ts", "[web] > AC-1 shows [all]", "a.spec.ts [web] > AC-1 shows [all]"),
        ("", "AC-1 shows all", "AC-1 shows all"),
    ],
)
def test_a_test_is_known_by_its_file_and_its_name(classname, name, test):
    assert CaseResult(name, "passed", classname=classname).test == test


TESTS = {
    "a.spec.ts": "test('opens the page', go);",
    "b.spec.ts": "describe('Filter', () => { test('AC-4 shows a message', go); });",
    "c.spec.ts": "describe('AC-5', () => { test('keeps the filter', go); });",
    "test_d.py": "def test_ac_6_is_bold(style):",
}


@pytest.mark.parametrize(
    ("name", "criterion", "file", "words"),
    [
        ("AC-4 shows a message", "AC-4", "b.spec.ts", "AC-4 shows a message"),
        # with the block around it in front, as Playwright, Vitest and Jest write it
        ("Filter › AC-4 shows a message", "AC-4", "b.spec.ts", "AC-4 shows a message"),
        ("[web] › Filter › AC-4 shows a message", "AC-4", "b.spec.ts", "AC-4 shows a message"),
        ("Filter > AC-4 shows a message", "AC-4", "b.spec.ts", "AC-4 shows a message"),
        ("Filter AC-4 shows a message", "AC-4", "b.spec.ts", "AC-4 shows a message"),
        ("AC-5 keeps the filter", "AC-5", "c.spec.ts", "AC-5"),
        ("test_ac_6_is_bold[a b-[1]]", "AC-6", "test_d.py", "test_ac_6_is_bold"),
    ],
)
def test_a_passing_test_is_found_in_its_file(name, criterion, file, words):
    assert mentions(name, criterion)
    assert find_test(name, criterion, TESTS) == (file, words)
    assert find_test(name, criterion, {"a.spec.ts": TESTS["a.spec.ts"]}) is None


def test_the_file_of_a_test_is_read_from_its_result(tmp_path):
    xml = '<testsuites><testsuite><testcase classname="c" name="n"/></testsuite></testsuites>'
    (tmp_path / "junit.xml").write_text(xml, encoding="utf-8")
    assert read_junit(tmp_path / "junit.xml") == [CaseResult("n", "passed", classname="c")]
