# Pipeline

## Flow

A gate (◆) carries the number of the stage it follows.

```
YOU: repository + name + description
      ◆ B0  is the repository fit to work on?
      ▼
1. Analyst ─────── objections or "too big" ──► YOU: answer · continue anyway · abandon
      ◆ B1
      ▼
2. Product Owner ◄──────── your comments ─────┐
      │ story + HTML mockups                  │
      ◆ B2  + story reviewer                  │
      ▼                                       │
3. YOU: approve the story ────────────────────┘
      ▼
4. Architect ───── story needs a change ──► YOU: back to the PO · build it anyway · abandon
      ◆ B4  + design reviewer
      ▼
5. Developer: code and unit tests ◄───────┐
      ◆ B5                                │ bugs from the QA report
      ▼                                   │ (after 3 rounds you decide)
6. QA: acceptance tests and report ───────┘
      ◆ B6
      ▼ ok
7. Delivery
      ◆ B7  all checks on the final commit + code reviewer
      ▼
YOU: accept · send back with comments · abandon
      ▼
branch feature/<name> in your repository
```

- You approve one specific version of the story. A new version needs a new approval.
- Your code is not changed until you accept. Accepting adds one branch and touches no file in
  your working tree. Apart from that the program writes only
  [the history of the run](#the-history-of-a-run) into your repository.
- You can read the technical design in the panel, but the run does not wait for you there.

## Gates

A gate is code. A failed check blocks; a reviewer only advises unless you set it to `blocking`.

| Gate | Stage folder | Document | What code checks |
|---|---|---|---|
| B0 start | (`core/preflight.py`) | none | the repository has a commit; uncommitted changes are left out only if you agree; `setup` works; lint, build, tests and existing acceptance tests are green before any change |
| B1 analysis | `analysis` | `01-analysis.md` | `go` carries no major objection and no open question; other verdicts give a reason (`too_big`: at least two parts); no files changed |
| B2 story | `story` | `02-story.md` | criteria numbered `AC-1`, `AC-2`, ...; each is Given/When/Then; out of scope is stated; every UI element has a mockup and the file exists; only mockups changed |
| B4 design | `tech_design` | `03-tech-design.md` | every criterion has a step and a way to check it; named files exist or are marked as new; no files changed |
| B5 development | `development` | `04-development.md` | there are changes, only in allowed files; `README.md` and `CLAUDE.md` exist; lint, build and tests are green |
| B6 QA | `qa` | `05-qa.md` | only acceptance tests and screenshots changed; lint and build are green; acceptance tests are green; nothing skipped; every criterion has a passing test with its number in the name, or a screenshot |
| B7 delivery | `delivery` | `06-delivery.md` | everything is committed; lint, build, tests and acceptance tests on the final commit |

- A rejected result goes back to its author, in the same session, at most `MAX_GATE_FIXES` times.
  Then you decide.
- A command that is not configured is reported as `not_configured`. That is not a pass you can
  rely on.
- When QA reports bugs, B6 records the failing tests and does not require them to pass.
- When you choose to deliver with open bugs, B7 records failing acceptance tests as `open_bugs`
  and lists them. Lint, build and unit tests still have to be green.

## Reviewers

Story, design and code each have a reviewer: a separate agent that only reads. Its mode is
`off`, `advisory` (default) or `blocking`. In `blocking`, a `high` finding fails the gate.

A finding has a severity, a file, a quote, a comment and a suggestion. Code drops findings whose
file or quote does not exist. The rest is written into the stage document, so you and the next
role see it.

## Developer and QA

- A round is a Developer turn that passed B5, followed by a QA turn.
- QA writes tests from the story's criteria. It gets the story, the design, the diff and the
  address of the running application, but not the Developer's report.
- QA's next turn starts with a fresh session. Only a fix for its own gate failure continues one.
- The Developer may change existing unit tests. Every changed or removed test is listed in
  `04-development.md` and in `06-delivery.md`.
- The Developer may not change acceptance tests, the stage documents, `.agent-dev.toml`,
  `.agent-dev/` or `.claude/`.
- After `MAX_DEV_QA_ROUNDS` rounds with bugs you choose: allow more rounds, deliver with open
  bugs, or abandon.

## Your decisions

| Question | Your options |
|---|---|
| Your repository has uncommitted changes | continue without them · check again |
| The project is not green before any change | check again · continue and skip the failing checks |
| The repository is not ready | try again |
| The Analyst has objections | answer and analyse again · continue anyway |
| Approve story version N? | approve · send back with comments |
| The Architect says the story needs a change | send back to the Product Owner · build it anyway |
| The Developer (or QA) has a question | answer |
| QA still finds bugs after N rounds | allow more rounds · deliver with open bugs |
| The result did not pass the gate | try again, with an optional note |
| The final checks did not pass | send back to the Developer |
| Accept the result? | accept and create the branch · send back with comments |
| Agent call limit reached | allow more calls |

Every question also offers **Abandon the run**.

## Pauses

| Status | Cause | What you do |
|---|---|---|
| `paused` | plan usage limit | **Resume** after the reset |
| `failed` | environment: setup, git, the application did not start | fix it, **Try again** |
| `running`, no worker | the worker was stopped or crashed | **Resume** |
| `stopped` | the next role is not connected to Claude yet | pick a simulated scenario |

The interrupted step starts again from its beginning and does not count as an attempt.

## Files in the target repository

```
<target repository>/
├─ .agent-dev.toml
└─ docs/specs/003-<feature>/
   ├─ 01-analysis.md       verdict, objections, your decisions
   ├─ 02-story.md          story, criteria, version and your approval
   ├─ mockups/*.html
   ├─ 03-tech-design.md    design, risks, sources, reviewer findings
   ├─ 04-development.md    what the Developer did, turn by turn
   ├─ 05-qa.md             every criterion and every bug, turn by turn
   ├─ screenshots/*.png    QA evidence
   └─ 06-delivery.md       how to check by hand, gate results, open points
```

The number is the next free one across all branches and all runs in progress that are not
abandoned. If the repository has no `README.md` or `CLAUDE.md`, the Developer creates them.

These files are on the feature branch. The history of a run is separate.

## The history of a run

```text
<target repository>/.agent-dev/history/2026-12-26-1843-<feature>/
├─ history.md       what happened and when, your decisions, gates, agent calls
├─ run.json         the same, for the panel
├─ events.jsonl     every operation
├─ 01-analysis.md ... 06-delivery.md, mockups/, screenshots/
└─ changes.patch    the code, unless you accepted the result
```

- The folder is brought up to date whenever the run stops: a question for you, a pause, a problem,
  the end. Folders of this computer are written as `<repo>`, `<clone>` and `~`.
- When the run ends (accepted, abandoned or stopped), the folder is committed on the branch you are
  on: one commit with nothing else in it, and no hook of yours runs. Your staged and unstaged
  changes stay as they are. Nothing is pushed.
- There is no commit, and the panel says why, when a merge, rebase, cherry-pick, revert or bisect
  is in progress, HEAD is detached, the repository has no commits, `.gitignore` ignores the folder,
  or git fails. Commit the folder yourself when you like.
- The clone does not contain the history, so agents and checks do not see it. Your own tools do:
  tell them to ignore `.agent-dev/` if that bothers them.
- History you have not committed does not count as an uncommitted change when a run starts.
- The panel reads finished runs from these files, in the repositories it has worked on. While a
  branch without the history commit is checked out, those runs are not listed.

To try the code of a run you did not accept:

```text
git switch -c try-it
git apply .agent-dev/history/<folder>/changes.patch
```

The patch was made against the commit after "Based on" in `history.md`. If the code has changed
since, add `--3way`.

## .agent-dev.toml

It tells agent-dev how to work with a repository. Commit it: the clone holds committed files only.

```toml
[commands]
setup = "uv sync"
lint = "uv run ruff check ."
build = ""
test = "uv run pytest tests/unit"
run = "uv run uvicorn app:app --port {port}"
acceptance = "uv run pytest tests/acceptance --junitxml={junit}"

[paths]
acceptance_tests = ["tests/acceptance/**"]
```

- Commands run in a shell at the repository root, with a 15 minute limit.
- `{port}` is filled into `run`. `acceptance` may use `{junit}`, `{url}` and `{port}`, and must
  write JUnit XML to `{junit}`. It also gets `AGENT_DEV_URL` and `AGENT_DEV_PORT`.
- The application must answer HTTP on `127.0.0.1` at that port within 60 seconds.
- `test` must not include the acceptance tests: they need the running application.
- Commands see a short list of environment variables (`target/commands.py`). API keys and other
  variables of your shell do not reach them.

## Roles

| Role | Tools | May write | Permission mode |
|---|---|---|---|
| Analyst | read, web search | nothing | `dontAsk` |
| Product Owner | read, write, edit | `mockups/` | `dontAsk` |
| Architect | read, web search and fetch | nothing | `dontAsk` |
| Developer | read, write, edit, shell | the clone, except acceptance tests, stage files, `.agent-dev.toml`, `.agent-dev/`, `.claude/` | `auto` |
| QA | read, write, edit, shell | acceptance tests, `screenshots/` | `auto` |
| Three reviewers | read | nothing | `dontAsk` |

The gates enforce what each role may write. Tool lists and permission modes take effect when a
role is connected to Claude.

## Limits

| Setting | Meaning | Default |
|---|---|---|
| `MAX_AGENT_CALLS` | agent calls per run before you are asked | 20 |
| `MAX_GATE_FIXES` | times an author may fix a rejected result | 2 |
| `MAX_DEV_QA_ROUNDS` | Developer-QA rounds before you are asked | 3 |
| `AGENT_TIMEOUT_MINUTES` | time limit of one agent call (used by real agents) | 45 |

A run without corrections takes 8 calls: 5 roles and 3 reviewers.
