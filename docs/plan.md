# Plan

Approved on 26 December 2026. Update the status here when a step is finished.

| Step | What becomes real | Status |
|---|---|---|
| 1 | the working skeleton, with simulated agents | **built** |
| 2 | Analyst and the connection to Claude | next |
| 3 | Product Owner and story reviewer | |
| 4 | Architect and design reviewer | |
| 5 | Developer | |
| 6 | QA and the Developer-QA loop | |
| 7 | code reviewer and delivery | |

## Goal

A program in the style of BMAD: you give a repository, a feature name and a description, and
Claude-based roles take it to a finished local branch.

Instead of a template with empty functions, step 1 builds a **working skeleton**: the whole
process can be clicked through on a small example application and ends with a real branch. The
agents return prepared answers instead of asking Claude. Then one role at a time becomes real, in
process order.

## Decisions

Taken by the user:

- A web panel on localhost.
- A local clone and Claude Code's `auto` mode.
- When the Analyst objects, the user decides.
- The result is a local branch. Nothing is pushed.
- Reviewers advise at first.
- Roles become real in process order.
- Model and effort per role are set in `.env` or in the panel.
- Developer and QA work in turns. Every stage writes its own file into the target repository.
- Everything is written in English.

Assumptions:

- Python 3.13, uv, FastAPI and Jinja2; no React or Node. Real agents run through the Claude Agent
  SDK.
- Login with a claude.ai plan, so runs use the plan's usage limits.
- One run is one feature and one story. The input is the path of a local repository.
- Stage files live in `docs/specs/NNN-name/`.
- If the target repository has no `README.md` or `CLAUDE.md`, the Developer creates them.

## What changed against the first plan, and why

| First plan | Problem | Now |
|---|---|---|
| most modules were empty stubs | contracts and gates could not be run | a working skeleton with simulated agents |
| git worktree | shares state with your repository and breaks when it moves | a local clone without a remote |
| AI reviewers block at once, code reviewed every round | many false alarms, each costing a round | advisory, code reviewed once at the end |
| up to 42 agent calls per run, plan limit handled last | a run may hit the limit half way | a call limit per run, pause and resume from the start |
| the Developer may not touch tests | a changed signature breaks old tests it cannot fix | the Developer owns unit tests, QA owns acceptance tests |
| QA declares its own evidence | it judges itself | our code runs the tests and matches them to criteria by number |
| a custom hook guards writes only | `auto` mode also reads outside the project | built-in read and write blocks |
| the start assumes a ready repository | many repositories have no commit or are dirty | a start gate |
| one stage spread over six places | hard to update one at a time | one stage, one folder |
| nothing about Windows | long paths, servers left running, busy ports | short clone path, process trees, a free port for every start |

## Changes made while building step 1

- **B6 also runs lint and build.** QA's test files passed B6 but would fail B5 or B7 later, and
  the Developer may not fix them.
- **Delivering with open bugs** records failing acceptance tests as `open_bugs` in B7. Without
  this, the choice led back to "the final checks did not pass".
- What `setup` creates or changes is kept out of the branch.
- The orchestrator commits with `--no-verify`, so hooks of the target repository do not run.

## Changed after step 1

- **The history of runs moved into the target repository** (`.agent-dev/history/`), committed by
  the program when a run ends. This side keeps only the runs in progress and a list of
  repositories. The stage files on the feature branch are as before.

## Step 1: what was built

Configuration, documentation, the engine, clone handling, six stages with contracts, gates and
document templates, first drafts of the eight prompts, the panel, and the example application with
the feature "Filter tasks by status" in four scenarios: `happy`, `objection`, `bugs`, `limit`.

No automated tests, as agreed.

Done when:

1. `uv sync`, `uv run ruff check .` and `uv run ruff format --check .` pass.
2. `uv run agent-dev demo` creates the example repository and `uv run agent-dev serve` opens the
   panel.
3. All four scenarios work in a browser. After `happy` the branch appears only after accepting,
   holds all stage files, and its tests run by hand are green.
4. A story sent back with comments gets a new version and waits for approval again.
5. A worker killed in the middle of a stage finishes after Resume. No process or port stays busy.
6. A change in Settings lands in `.env`, comments stay, a bad value is refused, and an API key does
   not appear in the page.
7. A foreign `Host`, and a POST with a foreign `Origin` (also another localhost port), are refused.
8. The repository holds no text in another language, and the README commands work as written.

## Next steps

On your own repository a run ends at the last role that is already real, so every step gives
something usable. The first automated tests come with step 2.

| Step | What becomes real | Done when |
|---|---|---|
| 2 | **Analyst** and the connection to Claude: token counting, pause on the plan limit, `agent-dev doctor` (login, and a short check that `auto` mode does not write outside the clone) | the verdict is right for 4 known ideas: good, pointless, unclear, too big |
| 3 | **Product Owner** and story reviewer | a story passes B2 and the reviewer catches a planted criterion that cannot be tested |
| 4 | **Architect** and design reviewer | the design covers every criterion, and an impossible story is sent back |
| 5 | **Developer:** suggesting `.agent-dev.toml`, copying needed files that are not in git, detecting weakened checks (`noqa`, skipped tests, changed configuration) | the example passes B5, then a small feature on `forex_forecast` |
| 6 | **QA and the loop:** Playwright CLI, new tests must fail on the old code (an import error does not count) | QA catches a planted bug and passes the correct version |
| 7 | **Code reviewer and delivery:** trial merge with the current base branch, secret scan, clone cleanup, automatic resume after a limit | a full run on `forex_forecast`, from description to accepted branch |

Later: a shorter path for small changes, Docker, pull requests, parallel runs.

## Patterns to reuse

| From | For |
|---|---|
| `qa-pipeline`: `src/qa_common/claude_cli.py` and `llm.py` (`_run_query`, `_parse`, `CLEARED_ENV`, `_make_claude_cli`) | the real agent in step 2 |
| the `create-spec` skill (`references/`: spec template, checklist, test stacks) | the Product Owner, QA and story reviewer prompts |

## Risks that remain

- Nobody knows yet how much of a plan's limit one run uses. Measure from step 2; the call limit
  works from the start.
- `auto` mode is not a hard barrier and Claude Code's sandbox does not work on native Windows.
  Until there is Docker, use trusted repositories only.
- The hardest part, the Developer-QA loop, runs with real agents only in steps 5 and 6. Its
  commands, ports and gates already work, and `auto` mode gets checked in step 2.
