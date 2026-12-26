# Architecture

## Processes

```
you ──► panel ── decision files ──► run folder ◄── state ── worker ──► clone ──accept──► your repo
          └──────────────── starts ─────────────────────────┘
```

At every stop the worker also writes the run's history into your repository. The panel reads
finished runs back from there.

| Process | Command | Job |
|---|---|---|
| Panel | `agent-dev serve` | shows runs, records decisions, edits settings, starts workers. Runs no agent, so closing it stops nothing |
| Worker | `agent-dev advance <n>` | executes steps until the run needs you, ends, hits a limit or fails, writes the history, then exits |
| Application under test | `run` in `.agent-dev.toml` | started on a free port for checks and QA, stopped with its whole process tree |

## State

```
<WORKSPACE_DIR>/
├─ repos.txt           repositories that hold history
└─ runs/<id>/          one run in progress
   ├─ run.json         state, gates, decisions, usage (written by workers)
   ├─ events.jsonl     operations
   ├─ decisions/       one file per decision (written by the panel)
   ├─ outputs/         what each agent returned
   ├─ logs/            output of commands and of the application
   ├─ worker.log  worker.lock  worker.pid
   └─ repo/            the clone

<your repository>/.agent-dev/history/<date>-<time>-<feature>/    what stays of a run
```

The id of a run is the date and time it was created. When a run has ended and its history is
complete in your repository, its folder here is removed: the clone at once, the rest when the
worker's log is closed. If the history cannot be written, the folder stays.

The state that drives a run stays out of your repository: whatever files a repository brings along
are only shown, never acted on.

`run.json` is replaced atomically. A file lock allows one worker per run; the operating system
drops it when the process dies.

The clone lives outside this repository on purpose: Claude Code also reads `CLAUDE.md` files of
parent folders.

## One turn of a stage

1. Remember the clone's commit (the checkpoint).
2. Start what must run while the author works (the application, for QA).
3. Call the agent. It returns data that fits the stage's contract.
4. Run the gate. If it fails, ask the same author again.
5. Call the reviewer, if the gate passed.
6. Render the stage document from the data, the gate result and your decisions.
7. Commit, and clear the checkpoint.

`core/flow.py` then maps the result to the next step. It is a pure function.

## Failures and recovery

| What happens | Result |
|---|---|
| plan usage limit | status `paused`; after Resume the step repeats |
| setup fails, the application does not start, git fails | status `failed`; **Try again** repeats the step |
| the worker is killed | the panel offers **Resume**; the new worker resets the clone to the checkpoint |
| agent call limit | a question to you |
| the history cannot be written | the run's folder stays; the panel says why and offers **Save the history** |

A worker on Windows puts itself in a job object, so its child processes die with it, also when it
is killed.

## Isolation and its limits

What protects you today:

- The clone holds committed files only, so not your `.env` files, and it has no remote.
- In your repository the program writes the history of the run, commits that folder when the run
  ends, and fetches one new branch when you accept. It changes nothing else and never pushes.
- The history holds your descriptions and comments, and you may push it. Folders of this computer
  are replaced by placeholders in it.
- Commands of the target repository get a short list of environment variables.
- Destructive git commands refuse to run outside a run's clone.
- Gates check in git which files each role really changed.
- The panel listens on 127.0.0.1 only, checks `Host` and `Origin` including the port (the
  application under test also runs on localhost), and shows mockups in a sandboxed frame.

What it does not do:

- **Commands of the target repository run with your user rights.** They can read and write what
  you can, and use the network. Gates see changes in the clone, not outside it. Until there is
  Docker isolation, use this only on repositories you trust.
- The orchestrator commits with `--no-verify`: git hooks of the target repository do not run. Put
  the checks you rely on into `.agent-dev.toml`.

Planned together with real agents (step 2, not built yet):

- Claude Code settings that block reads and writes outside the clone, no claude.ai connectors, no
  auto memory or personal settings, and a rule against `git push`.
- `agent-dev doctor`, which checks the login and tries that `auto` mode does not write outside the
  clone.

Even then `auto` mode is not a hard barrier, and Claude Code's sandbox is not available on native
Windows.

## Decisions

| Decision | Why |
|---|---|
| Own program, not Archon, bmad-loop or Claude Code workflows | Archon needs WSL2 for full Windows support and runs Claude without permission prompts; bmad-loop covers implementation only; workflows take no input from you mid-run |
| Local clone, not a git worktree | a worktree shares branches, stash and git configuration with your repository, and breaks when the repository moves |
| Only the orchestrator commits | every commit is one finished step, so a repeat can start from a clean state |
| What `setup` creates or changes stays out of the branch | lock files and build output are not part of the feature |
| Code renders the stage documents | the same layout every time, and later roles cannot rewrite earlier documents |
| Evidence from JUnit XML and screenshot files | QA must not certify itself |
| Reviewers advise at first | LLM reviewers reject much correct work, and each false alarm costs a round. Switch one to `blocking` after it has caught planted mistakes and passed correct work |
| Code is reviewed once, at the end | review in every round is where tokens go |
| Files instead of a database | readable, with one kind of writer per file |
| History in the target repository | it travels with the code it describes, and this side stays small |
| Panel without JavaScript | small attack surface; a page refresh is enough |
| The panel process opens the folder dialog | a browser never gives a page the path of a picked folder |

## Sources

Checked when the plan was written (December 2026):

- [Anthropic: harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps)
- [AWS: a gated review pipeline for coding agents](https://aws.amazon.com/blogs/devops/building-a-gated-review-pipeline-for-ai-coding-agents-on-aws/)
- [Study of LLM code reviewers](https://arxiv.org/html/2603.00539v1) and [Tokenomics of agent pipelines](https://arxiv.org/html/2601.14470v1)
- Claude Code: [permission modes](https://code.claude.com/docs/en/permission-modes), [permissions](https://code.claude.com/docs/en/permissions), [sandboxing](https://code.claude.com/docs/en/sandboxing), [workflows](https://code.claude.com/docs/en/workflows), [settings in the Agent SDK](https://code.claude.com/docs/en/agent-sdk/claude-code-features)
- [Using the Agent SDK with a claude.ai plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- [Archon on Windows](https://archon.diy/deployment/windows/), [bmad-loop](https://github.com/bmad-code-org/bmad-loop), [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD)
- [Playwright CLI](https://playwright.dev/agent-cli/introduction)
