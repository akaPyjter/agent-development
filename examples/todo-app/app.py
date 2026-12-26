"""Web pages of the todo list. Server-rendered HTML, no JavaScript."""

from html import escape
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from todos import Task, TaskStore

app = FastAPI(title="Todo")
store = TaskStore(["Buy milk", "Walk the dog", "Read a book"])
store.toggle(3)

STYLE = """
body { font-family: system-ui, sans-serif; max-width: 30rem; margin: 2rem auto; }
ul { list-style: none; padding: 0; }
li { display: flex; gap: .5rem; align-items: center; margin: .4rem 0; }
li[data-done="true"] span { text-decoration: line-through; color: #777; }
"""


def task_item(task: Task) -> str:
    mark = "✓" if task.done else "○"
    return (
        f'<li data-testid="task-{task.id}" data-done="{str(task.done).lower()}">'
        f'<form method="post" action="/tasks/{task.id}/toggle">'
        f'<button aria-label="Toggle">{mark}</button></form>'
        f"<span>{escape(task.title)}</span></li>"
    )


def render(tasks: list[Task]) -> str:
    items = "\n".join(task_item(task) for task in tasks)
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Todo</title><style>{STYLE}</style></head>
<body>
<h1>Todo</h1>
<form method="post" action="/tasks">
  <input name="title" placeholder="New task" required data-testid="new-title">
  <button data-testid="add">Add</button>
</form>
<ul data-testid="tasks">
{items}
</ul>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return render(store.all())


@app.post("/tasks")
def add_task(title: Annotated[str, Form()] = "") -> RedirectResponse:
    if title.strip():
        store.add(title)
    return RedirectResponse("/", status_code=303)


@app.post("/tasks/{task_id}/toggle")
def toggle_task(task_id: int) -> RedirectResponse:
    try:
        store.toggle(task_id)
    except KeyError as error:
        raise HTTPException(404, "No such task") from error
    return RedirectResponse("/", status_code=303)
