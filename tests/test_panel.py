"""The panel, asked as a browser would."""

import re

import pytest
from fastapi.testclient import TestClient

from agent_dev.config import load_settings
from agent_dev.core.engine import open_store
from agent_dev.core.models import Status, Step
from agent_dev.web import routes
from agent_dev.web.app import create_app

PORT = 8321


@pytest.fixture
def panel(settings, monkeypatch):
    monkeypatch.setattr(routes, "spawn_worker", lambda store, run_id: None)  # tests move the run
    address = f"http://127.0.0.1:{PORT}"
    with TestClient(create_app(PORT), base_url=address, headers={"origin": address}) as client:
        yield client


def test_the_questions_are_answered_in_a_form(panel, start):
    drive = start("questions")
    run = drive.advance()
    page = panel.get(f"/runs/{run.id}").text
    assert page.count("<fieldset") == 2
    chosen = re.findall(r'name="(answer-Q-\d)" value="([^"]+)" checked', page)
    assert chosen == [
        ("answer-Q-1", "Yes, start with all tasks"),
        ("answer-Q-2", "Yes, until I choose something else"),
    ]
    sent = panel.post(
        f"/runs/{run.id}/decisions",
        data={
            "question_id": run.question.id,
            "action": "answer",
            "answer-Q-1": "No, start with the open tasks only",
            "answer-Q-2": "Yes, until I choose something else",
            "own-Q-2": " Yes, but only on this computer ",
            "text": "Thanks",
        },
        follow_redirects=False,
    )
    assert sent.status_code == 303
    run = drive.advance()
    assert run.step == Step.APPROVAL
    assert run.decisions[0].answers == {
        "Q-1": "No, start with the open tasks only",
        "Q-2": "Yes, but only on this computer",
    }
    page = panel.get(f"/runs/{run.id}?step=analysis").text
    assert "Yes, but only on this computer" in page and "pass 3, check" in page


def test_both_looks_stand_side_by_side_and_you_choose_one(panel, start):
    drive = start("happy")
    run = drive.advance()
    page = panel.get(f"/runs/{run.id}?step=story").text
    for look in ("current", "refreshed"):
        address = f"/runs/{run.id}/mockups/{look}/filter-bar.html"
        assert f'src="{address}"' in page and "data-testid" in panel.get(address).text
    assert 'value="approve_refreshed"' in panel.get(f"/runs/{run.id}").text
    for name in ("../run.json", "current/../../run.json", "other/filter-bar.html"):
        assert panel.get(f"/runs/{run.id}/mockups/{name}").status_code == 404
    panel.post(
        f"/runs/{run.id}/decisions",
        data={"question_id": run.question.id, "action": "approve_refreshed"},
    )
    drive.advance()
    page = panel.get(f"/runs/{run.id}?step=story").text
    assert f"/runs/{run.id}/mockups/filter-bar.html" in page and "current look" not in page


def test_an_unknown_action_and_a_missing_comment_are_refused(panel, start):
    drive = start("objection")
    run = drive.advance()
    url, question = f"/runs/{run.id}/decisions", {"question_id": run.question.id}
    assert panel.post(url, data={**question, "action": "delete"}).status_code == 400
    assert panel.post(url, data={**question, "action": "answer"}).status_code == 400
    old = panel.post(url, data={"question_id": "q0", "action": "answer"}, follow_redirects=False)
    assert old.status_code == 303 and drive.advance().status == Status.WAITING


def test_every_job_can_be_set_and_a_bad_combination_is_explained(panel, settings):
    page = panel.get("/settings").text
    for name in ("ANALYST_MODEL", "ANALYST_CHECK_MODELS", "ANALYST_CHALLENGE_MODE", "QA_EFFORT"):
        assert page.count(f'name="{name}"') == 1
    assert "usage credits" in page
    bad = panel.post("/settings", data={"ANALYST_MIN_PASSES": "5", "ANALYST_MAX_PASSES": "3"})
    assert bad.status_code == 400 and "cannot be more than ANALYST_MAX_PASSES" in bad.text
    assert "Saved." in panel.post("/settings", data={"ANALYST_MAX_PASSES": "4"}).text


def test_the_check_models_are_edited_one_per_line(panel, settings):
    lines = "claude-opus-5-5\r\nclaude-haiku-5-5\r\n"
    saved = panel.post("/settings", data={"ANALYST_CHECK_MODELS": lines}).text
    assert "claude-opus-5-5\nclaude-haiku-5-5</textarea>" in saved
    assert load_settings().check_models == ("claude-opus-5-5", "claude-haiku-5-5")


def test_other_sites_cannot_use_the_panel(panel):
    other = {"origin": "http://127.0.0.1:9999"}
    assert panel.post("/settings", data={}, headers=other).status_code == 403
    assert panel.get("/", headers={"host": "evil.example"}).status_code == 400


def test_full_auto_is_a_box_to_tick(panel, repo, monkeypatch):
    ticked = 'name="full_auto" checked'
    page = panel.get("/runs/new").text
    assert 'name="full_auto"' in page and ticked not in page
    form = {"repo": str(repo), "feature": "f", "description": "d", "full_auto": "on"}
    monkeypatch.setattr(routes, "choose_folder", lambda start: str(repo))
    assert ticked in panel.post("/runs/new/browse", data=form).text
    assert ticked in panel.post("/runs", data={**form, "description": ""}).text

    def created(data):
        address = panel.post("/runs", data=data, follow_redirects=False).headers["location"]
        shown = 'data-testid="full-auto"' in panel.get(address).text
        return open_store().load(int(address.rpartition("/")[2])).full_auto, shown

    assert created(form) == (True, True)
    del form["full_auto"]  # as a browser sends a box that is not ticked
    assert created(form) == (False, False)


def test_a_decision_that_failed_is_tried_again_and_not_asked_again(panel, start):
    drive = start("questions")
    run = drive.advance()
    run.status, run.message = Status.FAILED, "a program has the file open"
    drive.store.save(run)
    page = panel.get(f"/runs/{run.id}").text
    assert "a program has the file open" in page and 'data-testid="resume"' in page
    assert 'data-testid="question"' not in page


def test_a_question_that_full_auto_is_answering_is_not_put_to_you(panel, start):
    drive = start("questions")
    run = drive.advance()
    assert 'data-testid="question"' in panel.get(f"/runs/{run.id}").text
    run.full_auto = True  # as if the worker had stopped between the question and its answer
    drive.store.save(run)
    page = panel.get(f"/runs/{run.id}").text
    assert 'data-testid="question"' not in page and 'data-testid="resume"' in page
