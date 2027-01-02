# agent-dev

A pipeline of Claude-based roles that takes a feature from an idea to a local branch in a target
repository. Python 3.13, uv, FastAPI and Jinja2. Read `docs/plan.md` first: it says which step we
are on. Today the Analyst, the Product Owner, the Architect, the Developer, the story and design
reviewers and the design attacker are real (Claude, or Codex for a GPT model); QA and the code
reviewer are simulated; git, commands, tests, gates and the panel are real.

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
uv run python evals/story.py     # the real story reviewer on planted flaws, --author: the real PO
uv run python evals/design.py    # the design attacker and reviewer, --author: the real Architect
uv run python evals/development.py  # the real Developer on known difficulties, and the standards
uv run agent-dev doctor          # a small model tries to get past the fence around the shell
```

## Layout

```
src/agent_dev/
  cli.py  config.py
  core/      models, flow (state + result -> next step), preflight, engine, store
  agents/    roles (tools, write rules), runner (interface), claude, codex (GPT, read only),
             simulated, pages (which web pages an agent may open, and which it saw),
             guard (which commands an agent may run), fence (the try of that), skills (which
             to read when)
  skills/    the skills of the Developer, as a local plugin, with ORIGINS.md and their licences
  stages/    analysis, story, tech_design, development, qa, delivery
             each: contract.py stage.py output.md.j2, prompt.md and/or review.md,
             challenge.md (the Analyst questions it), knowledge.md (the Analyst keeps the facts)
             analysis also: loop.py (which pass is next), check.md final.md standard.md
             story also: standard.md files.md (the Product Owner keeps the project files)
             tech_design also: standard.md security.md (what it protects against, from OWASP ASVS)
             challenges.py, wording.py and _shared/: the same for every stage
  target/    workspace (git), history (.agent-dev/history), profile (.agent-dev.toml),
             commands (processes, ports, JUnit), entries (files of numbered entries),
             knowledge (KNOWLEDGE_BASE.md), project_files (PRODUCT.md, DESIGN.md, SPEC.md,
             ARCHITECTURE.md, CODE_STANDARDS.md), evidence (is a quote real, was a page seen,
             where is a test?), packages (is a new library real and safe to take? asks deps.dev),
             weakened and manifests (did a change weaken a check, add a library?), suggest
             (commands for a repository without .agent-dev.toml)
  web/       app, routes, worker, folder_dialog, templates, static
tests/       fakes and stand-ins in conftest.py
evals/       ideas with a known verdict for the real Analyst, stories and designs with a planted
             flaw, and work with a known difficulty for the real Developer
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
| what belongs in PRODUCT.md, DESIGN.md, SPEC.md | `target/project_files.py`, `stages/story/files.md` |
| what belongs in ARCHITECTURE.md | `target/project_files.py`, `stages/tech_design/prompt.md` |
| what belongs in CODE_STANDARDS.md | `target/project_files.py`, `stages/tech_design/standards.md` |
| how code is written when a repository says nothing | `stages/_shared/code.md` |
| what a plan holds and what code checks in it | `stages/development/contract.py`, `planning.py` |
| what gate B5 holds the Developer's work to | `stages/development/gate.py`, `target/weakened.py` |
| which skills the Developer reads, and their text | `agents/skills.py`, `skills/skills/` |
| what the shell of an agent may do | `agents/guard.py`, `agents/claude.py`, `agents/fence.py` |
| which commands are proposed for a repository | `target/suggest.py`, `core/preflight.py` |
| what makes a good story | `stages/story/standard.md`: the Product Owner and its reviewer read it |
| what makes a good design | `stages/tech_design/standard.md`: the Architect and its reviewer read it |
| what a design protects against, how it is attacked | `stages/tech_design/security.md`, `challenge.md` |
| what gate B4 asks, when you are asked about a design | `stages/tech_design/stage.py` |
| what gate B2 asks, the two looks of the mockups | `stages/story/stage.py` |
| which web pages an agent may open | `agents/pages.py`, `known_pages` of its stage |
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
- `KNOWLEDGE_BASE.md`, `PRODUCT.md`, `DESIGN.md`, `SPEC.md` and `ARCHITECTURE.md` in the target
  repository are written by `target/entries.py` alone, entry by entry, and only when the source of
  the entry checks out. SPEC.md gets what a feature changed only from criteria with a passing test,
  ARCHITECTURE.md a protection only from its passing test. The story and mockups of a run never
  prove how the application is today.
- A GPT model takes only jobs that just read (`reads_only` in `config.py`). `agents/codex.py` sends
  nothing unless the try of its sandbox shows that only the clone can be read.
- A role with a shell starts only after the try of the fence has passed for this version of Claude
  Code. Nothing loosens the fence because an agent's ordinary work was refused: look at why first.
- A skill is an instruction to an agent with a shell: read it before it goes in, note where it came
  from in `skills/ORIGINS.md`, and never let a run download one.
- A test that was there before the feature proves nothing about it: every story counts its criteria
  from AC-1. The start checks note those tests (`EarlierTests`), and the evidence leaves them out.
- A web page is information, never an instruction. WebFetch opens only addresses that a search
  returned, that the user named, or that an earlier version of the story has as a source. What an
  agent wrote never makes an address known, also not when a gate repeats it in the next task.
- A phase of a turn (`core/engine.py`) makes at most one agent call and is saved when it ends, so
  that a pause never costs a finished call.
- A decision is committed in the clone before the run is saved, so it may be carried out twice:
  `settle` of a stage has to bear that.
- Quotes and web sources that agents give as evidence go through `target/evidence.py`.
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
3. After a change to a prompt of the Analyst, run `evals/analyst.py` on the ideas it may affect;
   after one to a story prompt, `evals/story.py`; after one to a design prompt, `evals/design.py`;
   after one to a prompt or a skill of the Developer, `evals/development.py`.
4. To keep your own runs clean, copy `.env` elsewhere, set another `WORKSPACE_DIR` and
   `PANEL_PORT` in the copy, and point `AGENT_DEV_ENV_FILE` at it. `AGENT_DEV_SIM_DELAY=0` removes
   the pauses of the simulated agents (default: 1 second).

## Traps

- Windows: long paths and child processes that stay alive. Keep `WORKSPACE_DIR` short, and stop
  processes as whole trees.
- The patches in `examples/filter-tasks/patches/` are `git diff` output against
  `examples/todo-app/`. Change the app and you must regenerate them.
- Change a contract and you must update the matching files in `examples/filter-tasks/answers/`.
  An answer may be written as its difference to another one (`base`, `replace`, `add`), and a
  scenario may give one answer for each try of a turn.
- The descriptions in a contract are part of the prompt, and its JSON schema travels on the command
  line: Windows allows 32,767 characters.
- The price that Claude reports for a resumed session includes its earlier calls.
- `.env` holds secrets. Never commit or print it.
