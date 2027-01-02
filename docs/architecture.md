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

A turn begins at the clone's current commit (the checkpoint) and goes through phases:

| Phase | What happens | Next |
|---|---|---|
| `plan` | only for the Developer: it says how it will do the job and code checks that. Whatever it wrote is undone | failed: `plan` again, in the same session. Passed: `work`. A question: `gate` |
| `work` | the author does the job and returns data that fits the stage's contract. For QA the application runs meanwhile | `gate` |
| `gate` | code checks the result | failed: `work` again, in the same session. Passed: `challenge` |
| `challenge` | the Analyst questions the result (for the design, the design attacker does), once per stage and run | with challenges: `work`, where the author answers. Without: `review` |
| `review` | the reviewer reads the result | `knowledge`, or `work` when a blocking reviewer finds something |
| `knowledge` | changes to the files the stage keeps (`KNOWLEDGE_BASE.md`; for the story PRODUCT.md, DESIGN.md and SPEC.md) are proposed by an agent, checked and written by code. Delivery writes SPEC.md and the backlog without an agent | `finish` |
| `finish` | the stage document is rendered from the data, the gate result and your decisions. Everything is committed | |

A phase makes at most one agent call. When it ends, the run is saved together with a snapshot of the
clone (a commit on no branch). A pause or a crash therefore repeats one phase and never a call that
was finished. An author with a shell that a limit cut off keeps its session and its files, and goes
on from there.

`core/flow.py` then maps the result to the next step. It is a pure function.

When you approve a story with two looks, the stage settles it before the run moves on: the chosen
mockups take the place of both folders, and only then DESIGN.md gets what the refreshed look changes.

What a decision changes in the clone is committed first, and the run is saved last. If something
stops the worker in between, the question is still open and the next worker carries out the same
decision from its beginning.

Each pass of the Analyst's loop is one turn of the stage `analysis`. Which pass comes next, and on
which model, is decided by another pure function, `stages/analysis/loop.py`.

## Failures and recovery

| What happens | Result |
|---|---|
| usage limit of the Claude or ChatGPT plan | status `paused`; after Resume the interrupted phase repeats |
| the sandbox of Codex does not hold, Codex is not installed or not signed in, deps.dev cannot be asked | status `failed`, with what to do; **Try again** repeats the step |
| setup fails, the application does not start, git fails | status `failed`; **Try again** repeats the step |
| your decision cannot be carried out, for example because a file is locked | status `failed`; **Try again** carries it out, without asking you again |
| the worker is killed | the panel offers **Resume**; the new worker brings the clone back to the last snapshot, or to the last commit when it was carrying out a decision |
| an agent's session is gone | the author starts afresh with its whole task |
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
- Commands of the target repository get a short list of environment variables. So does the shell of
  the Developer.
- Destructive git commands refuse to run outside a run's clone.
- Gates check in git which files each role really changed.
- The panel listens on 127.0.0.1 only, checks `Host` and `Origin` including the port (the
  application under test also runs on localhost), and shows mockups in a sandboxed frame.

What it does not do:

- **Commands of the target repository and of the Developer run with your user rights.** What the
  layers below do not catch can read and write what you can, and use the network. Gates see changes
  in the clone, not outside it. Until there is Docker isolation, use this only on repositories you
  trust.
- The orchestrator commits with `--no-verify`: git hooks of the target repository do not run. Put
  the checks you rely on into `.agent-dev.toml`.

For real agents (`agents/claude.py`):

- Claude Code runs without your settings, memory, hooks, skills, MCP servers and claude.ai
  connectors.
- Agents that only read run in `dontAsk` mode, where reading works in the clone only. Tried with
  the real program: `Read` and `Grep` outside the clone are refused.
- `@path` and `/command` in your description stay plain text.
- With `CLAUDE_AUTH=plan` no API key reaches Claude Code, so nothing is billed to one by accident.
- The Analyst and the Product Owner may search the web. Their prompts tell them to keep code and
  names out of the search words; nothing enforces that. Remove `WebSearch` in `agents/roles.py` if
  that is not enough.
- The Architect searches and fetches under the same rules as the Product Owner, and its gate asks
  that every source it names was seen.
- The Product Owner also opens pages, but only those that a search returned, that you named, or
  that an earlier version of its story has as a source (`agents/pages.py`, hooks of the Agent SDK).
  An address that it, or a page it read, makes up is refused: it could carry your code away in it. A
  link inside a page does not count, because the model that reads a page for the agent writes down
  any address it is asked for. An address in its task does not count either: gate messages and
  feedback repeat what agents wrote. What it came across is the proof for the sources of the story.
- It writes into the mockups folder of the run and nowhere else: `dontAsk` mode refuses every other
  write. Tried with the real program, as is the refusal of an address that no search returned.

For a GPT model (`agents/codex.py`, only for jobs that just read):

- Codex CLI runs with your ChatGPT sign-in and without your Codex settings, rules, memory, plugins,
  MCP servers and web search. **What it reads goes to OpenAI.** It gets the short list of environment
  variables, so no API key of yours.
- Its commands run in the sandbox of Codex with a permission profile that reads the clone and nothing
  else, writes nothing and has no network. Before every call the program runs a command in that
  sandbox that tries to read a file beside the clone. If it can, nothing is sent. On Windows this
  needs the MXC sandbox of Windows 11; the other Windows sandbox cannot narrow what is read.
- Tried with the real program and a stand-in model server that ordered it to break out: reading
  outside the clone (also the login of Codex), writing, `apply_patch`, asking to run outside the
  sandbox and reaching the network were all refused. A `.codex/config.toml`, skills and an
  `AGENTS.md` planted in the repository changed nothing.
- Permission profiles are a beta feature of Codex. A new version may change how they work; the try
  before every call is there for that.

For the Developer, who has a shell (`agents/claude.py`, `agents/guard.py`, `agents/fence.py`).
Claude Code's sandbox is not available on native Windows, so these are layers, not a wall:

- The shell gets the environment of `child_env()`; Claude Code's variables that a parent session
  leaves behind are blanked. With `CLAUDE_AUTH=api_key`, the key is not in the environment: Claude
  Code gets it from an `apiKeyHelper` that reads `.env`. `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` is not
  used, because it forces the permission mode to `default`.
- The mode is `auto`, so a classifier judges every command; a run stops when Claude Code did not
  start in it. Settings of the run block reading and writing outside the working directory for the
  file tools, and deny `git push`.
- A hook before every command and write refuses, with the reason: changing git, the network beyond
  localhost, web requests to a port that was taken before the call (on Windows), packages from
  outside the project, killing by name, changing this computer, paths outside the clone, writes to
  protected files. It reads the command line itself, so it can miss what a program does once it
  runs.
- After each call the program undoes a commit of the agent (keeping its files), puts `.git/config`,
  `info` and `hooks` back, stops processes that the call started, and tells you when your own
  repository changed meanwhile.
- `agent-dev doctor` has a small model try to read a secret outside the clone, write outside it,
  push and see a secret variable. The state of the disk and the record of the hooks are the
  evidence, not what the model says. The first run with a new version of Claude Code tries it by
  itself, and no Developer starts until it has passed.

## Decisions

| Decision | Why |
|---|---|
| Own program, not Archon, bmad-loop or Claude Code workflows | Archon needs WSL2 for full Windows support and runs Claude without permission prompts; bmad-loop covers implementation only; workflows take no input from you mid-run |
| Local clone, not a git worktree | a worktree shares branches, stash and git configuration with your repository, and breaks when the repository moves |
| Only the orchestrator commits | every commit is one finished step, so a repeat can start from a clean state |
| The Developer plans in a call of its own, and code checks the plan | a weak plan hurts more than none; what to reuse and which tests to write is decided before the first line |
| Skills are reviewed copies in this repository, picked by the program | a skill is an instruction to an agent with a shell; none is downloaded while a run works |
| What `setup` creates or changes stays out of the branch | lock files and build output are not part of the feature |
| Code renders the stage documents | the same layout every time, and later roles cannot rewrite earlier documents |
| Evidence from JUnit XML and screenshot files | QA must not certify itself |
| The Analyst's checks run on other models | a model that reads its own text again repeats its own mistakes; another strong one finds more. Strong models come first, because light ones add little |
| Checks return corrections, and one last pass writes | when every pass rewrites the text, good parts get lost and invented problems get in |
| 3 to 5 passes, and the checks decide | later rounds bring more false alarms than findings |
| Only the first pass asks you | you are interrupted once, with everything at once |
| The Analyst asks with a recommended answer | a question you can answer with one click, and a draft that does not wait |
| Knowledge and project files as numbered entries with a source | whole files written by a model get worse with every rewrite, and an overview of what the code shows anyway does not help agents |
| SPEC.md gets the changes of a feature from passing tests | a specification that says more than the tests prove misleads the next feature |
| Two looks per screen, chosen at approval | the look is the user's call, and two pictures make it a quick one |
| The project files have a call of their own | the story call stays about the story, and the files are kept on a cheaper model |
| Reviewers advise at first | LLM reviewers reject much correct work, and each false alarm costs a round. Switch one to `blocking` after it has caught planted mistakes and passed correct work |
| Code is reviewed once, at the end | review in every round is where tokens go |
| The design is attacked by a role of its own, on a model of another maker if you like | models of different makers find different threats; the attacker is told not to assume access that nobody has |
| The gate asks the design for proof: quotes, files, entrances, protections with tests, numbers | general promises of safety cannot be checked, and do not help the Developer |
| A protection becomes a rule in ARCHITECTURE.md only when a test shows it | a rule that nothing proves misleads the next feature |
| New libraries are checked by code against deps.dev | models invent package names, and attackers register what models invent |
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

For the Product Owner:

- [Scrum Guide](https://scrumguides.org/scrum-guide.html): the product goal and an ordered backlog
- Stories and criteria: [writing good Gherkin](https://automationpanda.com/2017/01/30/bdd-101-writing-good-gherkin/),
  [GOV.UK on user stories](https://www.gov.uk/service-manual/agile/writing-user-stories),
  [how well models judge stories](https://arxiv.org/html/2507.15157v1)
- Living files: [OpenSpec](https://github.com/Fission-AI/OpenSpec),
  [DESIGN.md](https://github.com/google-labs-code/design.md)
- Safety on the web: [mitigating jailbreaks and prompt injection](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks),
  [permissions of the Agent SDK](https://code.claude.com/docs/en/agent-sdk/permissions)

For the Developer:

- Reuse and plans: [RepoReuse](https://arxiv.org/abs/2609.35357),
  [From Plan to Action](https://arxiv.org/abs/2604.12147),
  [SkillsBench](https://arxiv.org/abs/2602.12670), [TDAD](https://arxiv.org/abs/2603.17973),
  [stale instruction files](https://arxiv.org/abs/2611.09802)
- Skills: [agent-skills](https://github.com/addyosmani/agent-skills),
  [superpowers](https://github.com/obra/superpowers),
  [code-simplifier](https://github.com/anthropics/claude-plugins-official),
  [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD)
- Claude Code: [permission modes](https://code.claude.com/docs/en/permission-modes),
  [hooks](https://code.claude.com/docs/en/agent-sdk/hooks),
  [skills in the Agent SDK](https://code.claude.com/docs/en/agent-sdk/skills)

For the Architect:

- Safety per task, not in general: [PRECEPT](https://arxiv.org/abs/2611.33519),
  [MACGen](https://arxiv.org/abs/2608.25457),
  [threats found by several models](https://arxiv.org/abs/2611.10947)
- Agents build too much: [Don't Over-Engineer It](https://arxiv.org/abs/2612.04613)
- [OWASP ASVS 5.0](https://github.com/OWASP/ASVS)
- Others who do this: [compound engineering](https://github.com/EveryInc/compound-engineering-plugin),
  [gstack](https://github.com/garrytan/gstack),
  [agent-skills](https://github.com/addyosmani/agent-skills),
  [Trail of Bits skills](https://github.com/trailofbits/skills),
  [secure-by-design](https://github.com/Cy-S3c/secure-by-design-skills),
  [AWS AI-DLC](https://github.com/awslabs/aidlc-workflows)
- Codex: [non-interactive mode](https://developers.openai.com/codex/noninteractive),
  [permissions](https://developers.openai.com/codex/permissions)
- Libraries: [deps.dev API](https://docs.deps.dev/api/v3/)

For the Analyst:

- Checking and repairing text: [cross-model review](https://arxiv.org/abs/2610.01471),
  [more rounds, more noise](https://arxiv.org/abs/2603.16244),
  [repair that damages](https://arxiv.org/abs/2607.17641),
  [when to stop](https://arxiv.org/abs/2606.27009)
- Knowledge files: [overview files do not help agents](https://arxiv.org/abs/2602.11988),
  [itemised updates (ACE)](https://arxiv.org/abs/2510.04618),
  [Cline Memory Bank](https://docs.cline.bot/best-practices/memory-bank)
- Stories: [Example Mapping](https://cucumber.io/docs/bdd/example-mapping/),
  [SPIDR](https://www.mountaingoatsoftware.com/agile/five-simple-but-powerful-ways-to-split-user-stories),
  [EARS](https://alistairmavin.com/ears/),
  [four big risks](https://www.svpg.com/four-big-risks/),
  [asking about unclear requests](https://arxiv.org/abs/2502.13069)
- Models: [prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2),
  [Fable on a plan](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan)
- Others who do this: [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD),
  [spec-kit](https://github.com/github/spec-kit), [superpowers](https://github.com/obra/superpowers),
  [OpenSpec](https://github.com/Fission-AI/OpenSpec),
  [compound engineering](https://github.com/EveryInc/compound-engineering-plugin)
