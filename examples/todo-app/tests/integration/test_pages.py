"""The pages as a browser meets them: over HTTP, with the task store behind."""

import pytest
from fastapi.testclient import TestClient

import app as web
from todos import TaskStore


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(web, "store", TaskStore(["Buy milk"]))
    with TestClient(web.app) as local:
        yield local


def test_a_new_task_shows_on_the_start_page(client):
    page = client.post("/tasks", data={"title": "Water the plants"})

    assert page.status_code == 200
    assert "<span>Water the plants</span>" in page.text
