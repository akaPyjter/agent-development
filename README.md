# agent-dev

Give it a local git repository, a feature name and a description. Claude-based roles take the
feature from the idea to a local branch: an Analyst challenges it, a Product Owner writes the story
and mockups, you approve, an Architect designs it, a Developer and QA work in turns until QA is
satisfied, and you accept the result.

**Status: step 1 of [the plan](docs/plan.md).** The whole pipeline runs, but the agents are
simulated: they return prepared answers for one example feature. Git, commands, tests, gates and
the panel are real. Nothing is sent to Claude and no tokens are used.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- git
- Windows 11 (developed and tried there)

## Try it

```
uv sync
uv run agent-dev demo
uv run agent-dev serve
```

`demo` creates the example todo app as a git repository and prints where. `serve` starts the panel
on http://127.0.0.1:8321. Open **New run**: the form is filled in for the example app. Pick a
scenario and start. **Browse...** opens your system's folder dialog. On a run's page, click a step in the progress bar to see only that step;
**Overview** shows everything again.

| Scenario | What you see |
|---|---|
| Everything goes through | approve the story, accept the result, get a branch |
| The Analyst objects | answer a question before the story is written |
| QA finds a bug | a second Developer round fixes it |
| Plan limit reached | the run pauses; press Resume |

The branch appears in the example repository only after you accept. Check it with
`git switch feature/filter-tasks-by-status`, then `uv run pytest`.

On your own repository, with **real agents**, a run stops after the start checks, because no role
is connected to Claude yet. The checks need an [`.agent-dev.toml`](docs/pipeline.md#agent-devtoml);
without one they report "not configured". Such a run also leaves its history there.

## Where the history is

Each run keeps its history in the repository it works on, in
`.agent-dev/history/<date>-<time>-<feature>/`: what happened, your decisions, gates, agent calls,
the stage documents, mockups and screenshots, and the code as `changes.patch` unless you accepted
it. When the run ends, the program commits that folder on the branch you are on. It never pushes.

agent-dev itself keeps only the working data of runs in progress and the list of repositories.
The panel reads finished runs from the checked-out files, so on a branch without the history commit
(for example the new feature branch) they are not listed until you switch back.
[More](docs/pipeline.md#the-history-of-a-run).

## Settings

Model and effort of every role, reviewer modes and limits are in `.env` (copy `.env.example`), or
on the **Settings** page, which edits the same file.

## Commands

| Command | What it does |
|---|---|
| `uv run agent-dev serve [--port N]` | the panel |
| `uv run agent-dev advance <run>` | work on a run until it needs you (the panel does this for you) |
| `uv run agent-dev demo [--dir PATH]` | create the example app |
| `uv run ruff check .` and `uv run ruff format --check .` | lint and format check |

## Read next

- [docs/pipeline.md](docs/pipeline.md): stages, gates, the Developer-QA loop, the files in your repo
  and the history of a run
- [docs/architecture.md](docs/architecture.md): processes, state, isolation, decisions
- [docs/plan.md](docs/plan.md): decisions taken and the steps to come
- [CLAUDE.md](CLAUDE.md): how to change this project

## Safety

Commands from the target repository run on your machine with your user rights. Use it on
repositories you trust. See [docs/architecture.md](docs/architecture.md#isolation-and-its-limits).
