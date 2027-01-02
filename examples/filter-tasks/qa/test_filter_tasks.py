"""Acceptance tests for filtering tasks by status, written from the story's criteria."""

import re
import uuid

TASK = re.compile(
    r'data-testid="task-(\d+)" data-done="(true|false)">.*?<span>(.*?)</span>', re.DOTALL
)
LINK = re.compile(r"<a\b[^>]*>")


def tasks(page: str) -> dict[str, tuple[int, bool]]:
    """Title to (id, done) of the listed tasks."""
    return {title: (int(number), done == "true") for number, done, title in TASK.findall(page)}


def chosen(page: str) -> list[str]:
    """The filters that the page marks as the current one, however their links are written."""
    marked = (tag for tag in LINK.findall(page) if re.search(r'aria-current="(?!false")', tag))
    return [found[1] for tag in marked if (found := re.search(r'data-testid="filter-(\w+)"', tag))]


def toggle(client, task_id: int, status: str = "all"):
    return client.post(f"/tasks/{task_id}/toggle", data={"status": status})


def add(client, done: bool = False) -> tuple[str, int]:
    title = f"task-{uuid.uuid4().hex[:8]}"
    client.post("/tasks", data={"title": title})
    task_id = tasks(client.get("/").text)[title][0]
    if done:
        toggle(client, task_id)
    return title, task_id


def test_ac_1_all_is_the_default_and_lists_every_task(client):
    open_title, _ = add(client)
    done_title, _ = add(client, done=True)
    page = client.get("/").text
    assert {open_title, done_title} <= tasks(page).keys()
    assert chosen(page) == ["all"]


def test_ac_2_active_lists_only_open_tasks(client):
    open_title, _ = add(client)
    done_title, _ = add(client, done=True)
    page = client.get("/?status=active").text
    shown = tasks(page)
    assert open_title in shown and done_title not in shown
    assert not any(done for _, done in shown.values())
    assert chosen(page) == ["active"]


def test_ac_3_done_lists_only_done_tasks(client):
    open_title, _ = add(client)
    done_title, _ = add(client, done=True)
    page = client.get("/?status=done").text
    shown = tasks(page)
    assert done_title in shown and open_title not in shown
    assert all(done for _, done in shown.values())
    assert chosen(page) == ["done"]


def test_ac_4_an_empty_result_shows_a_message(client):
    add(client)
    open_ids = [number for number, _ in tasks(client.get("/?status=active").text).values()]
    for task_id in open_ids:
        toggle(client, task_id)
    page = client.get("/?status=active").text
    for task_id in open_ids:  # leave the list as it was
        toggle(client, task_id)
    assert "No tasks match this filter." in page


def test_ac_5_marking_a_task_keeps_the_chosen_filter(client):
    title, task_id = add(client)
    response = toggle(client, task_id, "active")
    assert response.url.params.get("status") == "active"
    assert title not in tasks(response.text)
    assert chosen(response.text) == ["active"]


def test_sec_1_a_status_from_the_address_never_reaches_the_page(client):
    add(client)
    page = client.get("/", params={"status": '"><script>alert(1)</script>'}).text
    assert "<script>" not in page
    assert chosen(page) == ["all"]
