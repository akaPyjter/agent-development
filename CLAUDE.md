# agent-dev

A pipeline of Claude-based roles that takes a feature from an idea to a local branch in a target
repository. Python 3.13, uv, FastAPI and Jinja2. Read `docs/plan.md` first: it says which step we
are on. Today the Analyst talks to Claude and the other agents are simulated; git, commands, tests,
gates and the panel are real.

## Principles

These hold for every step of the plan.

1. **Everything is in English:** code, prompts, documentation, the panel and the files written into
   the target repository, also when that repository's own `CLAUDE.md` asks for another language.
   The user may type a feature description in any language.
2. **Every stage leaves its file in the target repository.** It creates the file, or updates it.
3. **No creator judges its own work.** A gate follows every stage: checks in code block, an AI
   reviewer advises. Evidence comes from tools (test results, git), not from what an agent says.
4. **Developer and QA take turns,** never at the same time.
5. **Model and effort of every role are settings** (`.env` or the Settings page). No model ID in
   code outside `config.py`.
6. **One stage is one folder,** and the whole process can always run on simulated agents.
7. **The history of a run lives in the target repository,** in `.agent-dev/history/`. This side
   keeps only what a run in progress needs, and a list of repositories.

## Commands

```
uv sync
uv run agent-dev demo            # example app in <WORKSPACE_DIR>/demo
uv run agent-dev serve           # panel on http://127.0.0.1:8321
uv run agent-dev advance <run>   # one worker, in this terminal
uv run ruff check .
uv run ruff format --check .
uv run pytest                    # simulated agents only: nothing is sent to Claude
uv run python evals/analyst.py   # the real Analyst on known ideas: uses your plan or API key
```

## Layout

```
src/agent_dev/
  cli.py  config.py
  core/      models, flow (state + result -> next step), preflight, engine, store
  agents/    roles (tools, write rules), runner (interface), claude, simulated
  stages/    analysis, story, tech_design, development, qa, delivery
             each: contract.py stage.py output.md.j2, prompt.md and/or review.md,
             challenge.md (the Analyst questions it), knowledge.md (the Analyst keeps the facts)
             analysis also: loop.py (which pass is next), check.md final.md standard.md
             challenges.py and _shared/: the same for every stage
  target/    workspace (git), history (.agent-dev/history), profile (.agent-dev.toml),
             commands (processes, ports, JUnit), knowledge (KNOWLEDGE_BASE.md),
             evidence (is a quote real?)
  web/       app, routes, worker, folder_dialog, templates, static
tests/       fakes and stand-ins in conftest.py
evals/       ideas with a known verdict for the real Analyst
examples/
  todo-app/      the app that simulated runs work on
  filter-tasks/  prepared answer of every role, mockup, patches, scenarios
```

## Where to change what

| To change | Edit |
|---|---|
| model, effort, reviewer mode, limits | `.env` or the Settings page |
| a new setting | `config.py` and `.env.example` |
| one stage: prompt, returned data, gate, document | `stages/<stage>/` |
| what makes a good analysis | `stages/analysis/standard.md`: every pass reads it |
| how many passes the Analyst takes, and on which model | `stages/analysis/loop.py`, settings `ANALYST_*` |
| how the Analyst challenges the others | `stages/_shared/challenge.md`, `stages/<stage>/challenge.md` |
| what belongs in the knowledge base | `target/knowledge.py`, `stages/development/knowledge.md` |
| a role's tools and what it may write | `agents/roles.py` |
| order of steps, questions, loops back, what full auto answers | `core/flow.py` |
| start checks | `core/preflight.py` |
| what a run's history holds | `target/history.py`, `target/history.md.j2` |
| panel pages | `web/templates/`, `web/routes.py` |
| how to check and run a target repository | `.agent-dev.toml` in that repository |

## Rules for changes

- `core/flow.py` stays pure: no files, no git, no settings.
- A stage imports contracts of earlier stages only.
- Agents return data and our code renders the stage document. Agents themselves write only
  mockups, code, tests and screenshots.
- `KNOWLEDGE_BASE.md` in the target repository is written by `target/knowledge.py` alone, entry by
  entry, and only when the source of the entry checks out.
- A phase of a turn (`core/engine.py`) makes at most one agent call and is saved when it ends, so
  that a pause never costs a finished call.
- Quotes that agents give as evidence go through `target/evidence.py`.
- `run.json` is written by workers only. The panel adds decision files and starts workers.
- Only the orchestrator commits. In the user's repository it writes the run's history folder,
  commits that folder alone when the run ends, and adds one branch when a result is accepted. It
  changes nothing else there and never pushes.
- The history in a repository is only shown. It must never start or steer a run.
- Destructive git commands live in `target/workspace.py` and refuse any folder that is not a run
  clone.
- Commands of the target repository get their environment from `child_env()`, never `os.environ`.
- The panel has no JavaScript. Raw HTML in stage documents is not rendered; mockups go into a
  sandboxed frame.
- A prompt keeps its `<!-- Draft: ... -->` line until it has run with a real agent.

## Checking a change

1. Run both ruff commands and `uv run pytest`.
2. Walk the scenario the change touches, in the panel. All of them for changes in `core/`: the
   tests replace the commands of the example app with stand-ins, the panel runs the real ones.
3. After a change to a prompt of the Analyst, run `evals/analyst.py` on the ideas it may affect.
4. To keep your own runs clean, copy `.env` elsewhere, set another `WORKSPACE_DIR` and
   `PANEL_PORT` in the copy, and point `AGENT_DEV_ENV_FILE` at it. `AGENT_DEV_SIM_DELAY=0` removes
   the pauses of the simulated agents (default: 1 second).

## Traps

- Windows: long paths and child processes that stay alive. Keep `WORKSPACE_DIR` short, and stop
  processes as whole trees.
- The patches in `examples/filter-tasks/patches/` are `git diff` output against
  `examples/todo-app/`. Change the app and you must regenerate them.
- Change a contract and you must update the matching files in `examples/filter-tasks/answers/`.
  An answer may be written as its difference to another one (`base`, `replace`, `add`).
- The descriptions in a contract are part of the prompt, and its JSON schema travels on the command
  line: Windows allows 32,767 characters.
- The price that Claude reports for a resumed session includes its earlier calls.
- `.env` holds secrets. Never commit or print it.
