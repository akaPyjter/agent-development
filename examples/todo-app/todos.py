"""The tasks, kept in memory."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass
class Task:
    id: int
    title: str
    done: bool = False


class TaskStore:
    def __init__(self, titles: Iterable[str] = ()) -> None:
        self._tasks: dict[int, Task] = {}
        for title in titles:
            self.add(title)

    def all(self) -> list[Task]:
        return list(self._tasks.values())

    def add(self, title: str) -> Task:
        title = title.strip()
        if not title:
            raise ValueError("A task needs a title")
        task = Task(max(self._tasks, default=0) + 1, title)
        self._tasks[task.id] = task
        return task

    def toggle(self, task_id: int) -> Task:
        task = self._tasks[task_id]
        task.done = not task.done
        return task
