import pytest

from todos import TaskStore


def test_add_strips_the_title_and_numbers_tasks():
    store = TaskStore(["first"])
    task = store.add("  second  ")
    assert (task.id, task.title, task.done) == (2, "second", False)


def test_add_rejects_an_empty_title():
    with pytest.raises(ValueError):
        TaskStore().add("   ")


def test_toggle_switches_done():
    store = TaskStore(["one"])
    assert store.toggle(1).done
    assert not store.toggle(1).done
