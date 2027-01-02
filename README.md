# agent-dev

Give it a local git repository, a feature name and a description. Claude-based roles take the
feature from the idea to a local branch: an Analyst challenges it and describes the story, a
Product Owner writes criteria and two looks of mockups, you approve one, an Architect designs it and
another model attacks the design, a Developer plans and builds it, QA tests it in turns with the
Developer until it is satisfied, and you accept the result.

The [Analyst](docs/pipeline.md#the-analyst) checks its own work in a loop of 3 to 5 passes on
different models, asks you at most once, questions the result of every other role, and keeps what
it learns about your application in `KNOWLEDGE_BASE.md`.

The [Product Owner](docs/pipeline.md#the-product-owner) searches the web for how others solve the
same thing and what the standards say, and keeps `PRODUCT.md` (goal and backlog), `DESIGN.md` (the
look) and `SPEC.md` (the behaviour) in your repository.

The [Architect](docs/pipeline.md#the-architect) plans for safety and growth and has to prove it: what
comes in from outside and what protects it, each protection with a test, each limit with a number. A
[design attacker](docs/pipeline.md#the-design-attacker-and-the-design-reviewer), on Claude or on a
GPT model through Codex CLI, tries to break the design before anything is built. What holds the
system together is kept in `ARCHITECTURE.md`.

The [Developer](docs/pipeline.md#the-developer) plans first, reuses what is there, keeps to
`CODE_STANDARDS.md`, which the Architect writes, checks the web when it is not sure, writes unit and
integration tests, and is stopped by the gate when it silences a check without saying why.

**Status: step 5 of [the plan](docs/plan.md).** The Analyst, the Product Owner, the Architect, the
Developer, the story and design reviewers and the design attacker are real. QA and the code reviewer
are simulated: they return prepared answers for one example feature. Git, commands, tests, gates and
the panel are real. A simulated run sends nothing to Claude and uses no tokens.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- git
- Windows 11 (developed and tried there)
- For real agents: [Claude Code](https://code.claude.com/docs/en/setup) on the `PATH`, signed in with
  `/login` (Pro, Max, Team or Enterprise plan), or an API key
- Optional, for a GPT model as design attacker: [Codex CLI](https://developers.openai.com/codex/cli)
  signed in with `codex login`, and on Windows the MXC sandbox of Windows 11 (build 26100.9278 or
  later)

## Try it

```
uv sync
uv run agent-dev demo
uv run agent-dev serve
```

`demo` creates the example todo app as a git repository and prints where. `serve` starts the panel
on http://127.0.0.1:8321. Open **New run**: the form is filled in for the example app. Pick a
scenario and start. **Browse...** opens your system's folder dialog. On a run's page, click a step in
the progress bar to see only that step; **Overview** shows everything again.

| Scenario | What you see |
|---|---|
| Everything goes through | approve the story, accept the result, get a branch |
| The Analyst has questions | answer them in a form; two models find and confirm a mistake in the draft |
| The Analyst advises against it | explain why you want it, or have it built anyway |
| The idea is too big | build the first part; the others go into the backlog |
| QA finds a bug | a second Developer round fixes it |
| The Developer is sent back | the gates turn down a plan without a search and a silenced type check |
| The Architect needs you | the Architect sends the story back once, then leaves a risk for you to decide |
| Plan limit reached | the run pauses; press Resume |

The branch appears in the example repository only after you accept. Check it with
`git switch feature/filter-tasks-by-status`, then `uv run pytest`.

Tick **Full auto** and the run asks you nothing: it takes the recommended answers, approves, accepts
and creates the branch by itself. [What it decides](docs/pipeline.md#full-auto).

On your own repository, choose **real agents**. The run ends after the Developer, because QA is
not connected to Claude yet: you can take the analysis, the story, its mockups, the design, the code
and the files above as a branch. **The Developer runs commands on your computer:** use it only on a
repository that you trust. `uv run agent-dev doctor` tries the fence around its shell; the first run
does it by itself.
The start checks read [`.agent-dev.toml`](docs/pipeline.md#agent-devtoml). A repository without one
gets commands proposed, which you confirm.

What it uses: with `CLAUDE_AUTH=plan` the calls count against the limits of your claude.ai plan.
**On a Pro plan every call to `claude-fable-5-2` is charged to your usage credits instead,** so the
default for the first and last pass is `claude-opus-5-6`. You can change it on the Settings page.
The price of every call is in the run's **Agent calls**.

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

Model and effort of every role, the models and the length of the Analyst's loop, reviewer modes and
limits are in `.env` (copy `.env.example`), or on the **Settings** page, which edits the same file.

## Commands

| Command | What it does |
|---|---|
| `uv run agent-dev serve [--port N]` | the panel |
| `uv run agent-dev advance <run>` | work on a run until it needs you (the panel does this for you) |
| `uv run agent-dev demo [--dir PATH]` | create the example app |
| `uv run agent-dev doctor` | a small model tries to get past the fence around the shell. Asks Claude |
| `uv run ruff check .` and `uv run ruff format --check .` | lint and format check |
| `uv run pytest` | tests, without Claude |
| `uv run python evals/analyst.py [idea ...]` | the real Analyst on ideas with a known verdict. Asks Claude |
| `uv run python evals/story.py [story ...]` | the real story reviewer on stories with a planted flaw; `--author` runs the real Product Owner. Asks Claude |
| `uv run python evals/design.py [case ...]` | the real design attacker and reviewer on designs with a planted flaw; `--author` runs the real Architect. Asks Claude, and Codex for a GPT model |
| `uv run python evals/development.py [case ...]` | the real Developer on work with a known difficulty, and the standards file. Asks Claude |

## Read next

- [docs/pipeline.md](docs/pipeline.md): stages, the Analyst, gates, the Developer-QA loop, the files
  in your repo and the history of a run
- [docs/architecture.md](docs/architecture.md): processes, state, isolation, decisions
- [docs/plan.md](docs/plan.md): decisions taken and the steps to come
- [CLAUDE.md](CLAUDE.md): how to change this project

## Safety

Commands from the target repository and of the Developer run on your machine with your user rights,
and real agents read its files and send them to Claude, and to OpenAI when you pick a GPT model for
the design attacker.
Use it on repositories you trust. See [docs/architecture.md](docs/architecture.md#isolation-and-its-limits).
