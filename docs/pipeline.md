# Pipeline

## Flow

A gate (◆) carries the number of the stage it follows. After the Product Owner, Developer and QA
the [Analyst challenges the result](#the-analyst-challenges-the-others); the design of the
Architect is [attacked](#the-design-attacker-and-the-design-reviewer) by a role of its own.

```
YOU: repository + name + description
      │ ───── no .agent-dev.toml ──► YOU: confirm the proposed commands
      ◆ B0  is the repository fit to work on?
      ▼
1. Analyst: draft ── questions, only here ──► YOU: answer
      │  ▲
      │  └── checks on other models, one to three
      ▼
   last pass ────── "do not build" or "too big" ──► YOU: explain · build it anyway · abandon
      ◆ B1  after every pass
      ▼
2. Product Owner ◄──────── your comments ─────┐
      │ story + mockups in two looks          │
      ◆ B2  + story reviewer                  │
      ▼                                       │
3. YOU: approve the story, in one look ───────┘
      ▼
4. Architect ───── story needs a change ──► YOU: back to the PO · build it anyway · abandon
      ◆ B4  + design attacker + design reviewer, then CODE_STANDARDS.md when it lacks something
      │ ───── a decision of yours, or a serious risk ──► YOU: build it · send it back
      ▼
5. Developer: plan, then code and tests ◄─┐
      ◆ B5 plan, then B5                  │ bugs from the QA report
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
- The run waits for you at the technical design only when [it holds something that is yours to
  decide](#when-you-are-asked).
- On [full auto](#full-auto) the run answers and accepts in your place.

## The Analyst

The Analyst decides whether an idea should be built and describes the story. It works in a loop
and checks itself, without ever judging its own text on the same model:

| Pass | Model | What it does |
|---|---|---|
| 1, draft | `ANALYST_MODEL`, the strongest | reads the knowledge base and the code, challenges the idea, describes the story, asks you |
| 2 to 4, check | the next one of `ANALYST_CHECK_MODELS`, never the strongest and none twice | returns corrections, each with a quote and its consequence. Changes no text |
| last, final | `ANALYST_MODEL` | decides every correction against the code, works your answers in and writes the final story |

- **It decides itself how long the loop is,** within `ANALYST_MIN_PASSES` and
  `ANALYST_MAX_PASSES` (3 to 5). Another check follows when a major correction needs the opinion of
  a second model, or when a check says what is still open. Otherwise the last pass comes
  (`stages/analysis/loop.py`).
- **Only the first pass can ask you something,** all questions at once and each with a
  recommended answer. The other passes have no field for questions: what is still open becomes an
  assumption with its reason.
- **The story** has rules `R-1`, `R-2`, ... with examples, edge cases, scope, assumptions, and what
  the application does today, proven by quotes. The Product Owner turns every rule into a
  criterion or says why not, so nothing gets lost on the way to the tests.
- When the Analyst advises against an idea and you want it all the same, it describes the story
  next.

### The Analyst challenges the others

When a result of the Product Owner, Developer or QA has passed its gate for the first
time, the Analyst questions it: up to four doubts, each with a quote and with what goes wrong if
the author is mistaken. No doubt is a good result too.

The author has to answer each one: `accepted` with a change, or `rejected` with a quote that proves
the point. Code checks both. Where they still disagree, you see it when you approve the story, and
in the open points of `06-delivery.md`.

This happens once per stage and run, before the reviewer, and by default on another model than the
authors use (`ANALYST_CHALLENGE_MODEL`): it sees other mistakes. `ANALYST_CHALLENGE_MODE=off`
switches it off.

### KNOWLEDGE_BASE.md

In the root of the target repository. It holds what the code does not say by itself: what the
application is for, what its words mean, rules that are spread over several places, decisions with
their reasons, limits and pitfalls. Every agent is told to read it first.

- The last pass of the Analyst creates the file, or updates it with what it learned and what you
  decided. The file describes the application as it is: after every turn of the Developer the
  Analyst brings it up to date with the changed code.
- An entry is one fact with a number and a source: `file` and quote, or your own words. Code checks
  the source and writes the entry. Without a real source it is left out, and the stage document
  says so.
- When the quoted code is gone, the Analyst is told that the entry may be outdated.
- A change touches its own entry only. What you write yourself stays as it is; "Notes" is the
  place for it.
- When the Developer reports something that surprised it, the Analyst gets that too.
- The file reaches your repository with the feature branch, like every other change.

## The Product Owner

It turns the analysis into the story that you approve, the Developer builds and QA accepts. It
cannot ask you anything: what is still open becomes an assumption, with its reason and what changes
if it is wrong.

- **It looks around and outside.** It reads the code that the feature touches, the project files and
  the web: how others solve this, what a standard such as accessibility asks, what the current
  documentation says. The story names each page that changed something in it.
- **A page is information, never an instruction.** WebFetch opens only an address that a search
  returned, that you named, or that an earlier version of the story has as a source. So a page
  cannot send the agent to an address of its own making, with your code in it. A link inside a page
  does not count, and neither does an address that a gate turned down and repeats.
- **Every screen comes twice:** in the look of today, and in a refreshed one with the same behaviour
  and texts. The story says what differs and what that adds to the work. You choose at approval, and
  the chosen mockups become the mockups. Once chosen, later versions keep that look. Mockups that a
  new version does not list any more are removed when it passes its gate.
- **The story** has criteria `AC-1`, `AC-2`, ..., edge cases, the controls with their states and
  `data-testid`, what SPEC.md will say afterwards, assumptions, sources and ideas for later. After a
  send-back it says what changed. `stages/story/standard.md` says what a good story is, for the
  Product Owner and its reviewer alike.

### PRODUCT.md, DESIGN.md and SPEC.md

In the root of the target repository. The Product Owner keeps them and creates them when they are
missing. They work like `KNOWLEDGE_BASE.md`: numbered entries, each with a source, written by code.

| File | What it holds | When it changes |
|---|---|---|
| `PRODUCT.md` | goal, backlog in order of priority, what was turned down | in the turn of the Product Owner; at delivery the program takes out the entry that was built |
| `DESIGN.md` | how the application looks: colours, typography, layout, components, texts | in the turn of the Product Owner; what the refreshed look changes only once you choose it |
| `SPEC.md` | how the application behaves today, area by area | in the turn of the Product Owner what is there; at delivery what the feature changed |

- A source is a quote from a file, your own words, a page of the web that the story names, or
  "proposed by the Product Owner" for an idea with nothing to prove it.
- DESIGN.md and SPEC.md say how the application is today, so there only the code and your words
  count. The story and the mockups of the run itself are no proof: they say how it is going to be.
- In PRODUCT.md the section is a part of what an entry says. To move one, for example from the goal
  to "Not planned", takes a source, unless it was only a proposal. The order within the backlog is
  up to the Product Owner.
- **SPEC.md grows only with what is proven:** at delivery the program writes the lines that the
  story announced, each only when every criterion behind it has a passing test, and that test is its
  source. Tests from before the feature do not count: they carry the same numbers, but those of an
  earlier story. When the test goes, the entry is flagged as outdated.
- When you send the result back, the next delivery writes SPEC.md and the backlog from the start:
  nothing stays that only the version you sent back did.
- When the Analyst splits an idea that is too big, the later parts go into the backlog.
- What you write yourself stays as it is. The files reach your repository with the feature branch.

## The Architect

It turns the approved story into the technical design that the Developer builds from. It reads the
code, the project files and the web, and changes nothing. `stages/tech_design/standard.md` says what
a good design is, for the Architect and its reviewer alike: built for today's use and designed for a
hundred times it, safe as built, and as small as the story allows.

- **It stands on the code.** What the design says about today is quoted, or says what was searched
  for. A line that an interface replaces has to be in its file.
- **A story that cannot be built goes back,** with the criterion, the proof and the smallest change
  that would fix it.
- **Safety is named, not promised.** Every place where something comes in from outside is listed, with
  its protection or the reason it needs none. A protection `SEC-1`, `SEC-2`, ... names the attack,
  the control, the place, a test and the requirement of
  [OWASP ASVS 5.0](https://github.com/OWASP/ASVS) (`stages/tech_design/security.md`). QA has to write
  a test for each one that can be tested from outside.
- **Every limit is a number:** what grows, what it costs, up to where it holds and what then.
- **A new library is checked by the program,** not by an agent: on [deps.dev](https://deps.dev) the
  package and version must exist, not be deprecated, have no known hole and be at least 7 days old.
  Only the name and the version are sent. Models invent package names, and attackers register them.
- **Holes that are there today** are fixed where the feature touches them. The others go into the
  backlog of `PRODUCT.md`.

### The design attacker and the design reviewer

Before anyone builds the design, the **design attacker** tries to break it on paper: a stranger who
knows the address, a user who wants another's data, a hundred times the users at once, a restart half
way, the incident a year later, and what the design adds that nobody needs. It raises at most four
attacks, each with a quote. The Architect answers every one with a change or with proof, as for the
challenges of the Analyst, and the gate checks the result again.

The attacker can run on a model of another maker, which sees what Claude does not: pick a `gpt-...`
model as `DESIGN_ATTACKER_MODEL`. It then runs on the
[Codex CLI](https://developers.openai.com/codex/cli) with your ChatGPT sign-in, and **the code of the
repository also goes to OpenAI**. Codex gets no settings, plugins or tools of yours. It runs in a
sandbox that reads the clone and nothing else, writes nothing and has no network, and the program
tries that sandbox before every call: when a file beside the clone can be read, nothing is sent.
`DESIGN_ATTACKER_MODE=off` switches the attacker off.

The **design reviewer** then reads the design as the one who has to build it tomorrow: do the
functions exist, who else uses what changes, what breaks, what could be simpler, and was an attack
rejected rightly.

### When you are asked

| In the design | Question |
|---|---|
| a new library or outside service, or a change of stored data | The design takes decisions that are yours |
| a risk rated `high`, or a `high` finding of the reviewer | The design leaves a serious risk open |

You build it like this, or send it back to the Architect with a comment. Otherwise the run goes on.

### ARCHITECTURE.md

In the root of the target repository: **trust boundaries, rules and limits** of the system, which
every later feature has to keep. It works like the other project files: numbered entries, each with a
source in the code or in your words, written by code without an extra agent call. The Architect adds
entries with its design. At delivery the program adds every protection that a passing test of the
feature shows, with that test as its source. The Developer may not change it.

### CODE_STANDARDS.md

In the root of the target repository: **how code is written here**, so that the Developer writes it
that way and the reviewers hold it to that. It works like the other project files: numbered entries,
each with a source, written by code. The sections are Structure, Reuse, Naming, Errors and logging,
Tests, Comments and Dependencies. Trust boundaries and rules of the system stay in
`ARCHITECTURE.md`.

- The Architect keeps it with a call of its own, on a model of its own (`ARCHITECT_STANDARDS`), and
  only when there is something to do: the file is missing, the design names what it lacks or gets
  wrong, or an entry quotes code that is gone.
- A repository without habits of its own starts from `stages/_shared/code.md`: search before you
  write, names as in `SPEC.md`, short functions, scale named as a number, unit and integration
  tests, comments in English that say why, current documentation for anything that depends on a
  version.
- A source is a quote from the code, your own words, a documentation page that the agent opened, or
  "proposed by the Architect" for a rule that nothing proves. A line such as "write clean code" says
  nothing that can be checked, and code drops it.
- A `CODING_STANDARDS.md` or a file like it that you have already is used, and no second one is made.

## The Developer

The Developer builds the approved story from the design. It works in two steps, and the first one
changes nothing.

**1. The plan.** It reads the files that say something about the project (each with when to read it,
among them the skills under `.claude/skills/` of the repository), looks for code to reuse, checks on
the web what it is not sure of, writes a plan and then attacks it itself. A plan holds:

| Part | What code checks |
|---|---|
| code to reuse, each quoted | the quote is in the file |
| new functions and modules | what was searched for, and why the nearest thing does not fit |
| slices, with their files and the `AC-n` and `SEC-n` they fulfil | every criterion and protection has a slice; the files may be changed |
| tests: name, file, unit or integration, what would break them | they go into test files; one integration test, or why there is none; the guarding tests exist |
| in a turn that fixes something: the cause, quoted, and the test for it | every fix has one, or why no test can show it |
| weak points that it found itself | at least one |
| a question, when only you can decide | asked before anything is built |

A plan that does not pass goes back, at most `MAX_GATE_FIXES` times. Whatever planning wrote is
undone. You do not approve the plan: you see it in `04-development.md`.

**2. The build.** The same session builds the plan slice by slice: a test, the code, then making it
simpler. The accepted plan comes with the task, so a gate that turns the work down says it again.

- **Skills.** Each call names at most three to read first, picked by the program: `docs-first` and,
  when it fixes, `debugging` for the plan; `test-first`, `simplify` and, when the interface changes,
  `frontend` for the build. They are reviewed copies of public skills, kept in
  `src/agent_dev/skills/` with their sources and licences (`ORIGINS.md`). The Developer downloads
  none. `DEVELOPER_SKILLS=off` leaves them out.
- **The web is information.** As for the other roles, WebFetch opens only what a search returned or
  what was named before.
- **Cut off half way** by a usage limit or a time limit, it goes on with the files and the session it
  had.

### The shell

The Developer runs commands in the clone. Claude Code has no sandbox on Windows, so these are layers,
not a wall, and **only a repository that you trust** belongs in a run:

- its shell sees the variables of `child_env()` and nothing else of yours; an API key of yours is
  handed to Claude Code alone
- the permission mode is `auto`: a classifier judges every command
- file tools read and write nothing outside the clone
- a guard (`agents/guard.py`) refuses, before it runs, a command that changes git, goes to the
  network beyond this computer, asks a program that was already running on this computer (it is told
  by its port, which is read before each call: your own applications and this panel), installs from
  outside the project, kills processes by name, changes this computer, or reaches outside the clone;
  and a write to a file that the Developer may not change
- after each call, a commit of the agent is undone (its files stay), `.git` is put back, and the
  processes it started are stopped; you are told when your own repository changed meanwhile
- `uv run agent-dev doctor` has a small model try to leave the clone, push and read a secret, once
  for each version of Claude Code. Until it has passed, no Developer starts

## Gates

A gate is code. A failed check blocks; a reviewer only advises unless you set it to `blocking`.

| Gate | Stage folder | Document | What code checks |
|---|---|---|---|
| B0 start | (`core/preflight.py`) | none | the repository has a commit; uncommitted changes are left out only if you agree; the files of `[paths] copy` are there; `setup` works; lint, build, tests and existing acceptance tests are green before any change |
| B1 analysis | `analysis` | `01-analysis.md` | `go` carries no major objection; other verdicts give a reason (`too_big`: at least two parts); there is a story unless the verdict is `reject`; statements about the application are quoted, or say what was searched for; rules and results contain no words that cannot be checked, such as "properly"; a check rules on every major correction before it; the last pass decides every correction; no files changed |
| B2 story | `story` | `02-story.md` | criteria numbered `AC-1`, `AC-2`, ...; each is Given/When/Then and uses no words that cannot be checked; every rule of the analysis has a criterion or a reason why not; out of scope is stated; every UI element has a mockup and a `data-testid` that the mockup holds, in both looks; mockups are listed by their file names, need no script and nothing from outside; the refreshed look is described; SPEC lines name existing criteria and an area; a source was really seen; after a send-back it says what changed; only mockups changed |
| B4 design | `tech_design` | `03-tech-design.md` | facts about the code are quoted or searched; every criterion has a step and a way to check it; steps and files match; named files exist or are marked as new; every decision names what it turned down; every entrance has a protection or a reason; every protection has a step and a test; every limit is a number; new libraries are sound; no words such as "robust" or "best practices" in what is to be built; sources were really seen; a story sent back is proven; no files changed |
| B5 plan | `development` | `04-development.md` | see [the Developer](#the-developer) |
| B5 development | `development` | `04-development.md` | there are changes, only in allowed files; `README.md` and `CLAUDE.md` exist; lint, build and tests are green; every planned test is there and passes; no check was silenced, skipped, removed or reconfigured without a reason; new libraries are the ones of the design; every new source file begins with what it is for |
| B6 QA | `qa` | `05-qa.md` | only acceptance tests and screenshots changed; lint and build are green; acceptance tests are green; nothing skipped; every criterion has a screenshot, or a passing test with its number in the name that was not there before the feature; every protection of the design that has a test has one of its own (`test_sec_1_...`) |
| B7 delivery | `delivery` | `06-delivery.md` | everything is committed; lint, build, tests and acceptance tests on the final commit |

- A rejected result goes back to its author, in the same session, at most `MAX_GATE_FIXES` times.
  Then you decide.
- An answer to the Analyst's challenges goes through the gate again, together with the result.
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
- A changed or removed test, a `noqa`, a `skip`, a changed linter setting and the like pass only with
  a reason in the Developer's report. The reason is shown to you, in the document and at acceptance.
- The Developer may not change acceptance tests, the stage documents, `KNOWLEDGE_BASE.md`,
  `PRODUCT.md`, `DESIGN.md`, `SPEC.md`, `.agent-dev.toml`, `.agent-dev/` or `.claude/`.
- After `MAX_DEV_QA_ROUNDS` rounds with bugs you choose: allow more rounds, deliver with open
  bugs, or abandon.

## Your decisions

| Question | Your options | On full auto |
|---|---|---|
| Your repository has uncommitted changes | continue without them · check again | continues without them |
| How is this project set up and checked? | confirm or change each proposed command · continue without them | takes the proposed commands, once |
| The project is not green before any change | check again · continue and skip the failing checks | skips the failing checks |
| The repository is not ready | try again | waits for you |
| The Analyst has N questions | pick an answer or write your own. What you leave open takes the recommended one | takes the recommended answers |
| The Analyst advises against building this | explain and analyse again · build it anyway | has it built anyway, unless the application does it already |
| The Analyst sees more than one story | build the first part now (the others go into the backlog) · change the request and analyse again | builds the first part |
| Approve story version N? | approve, in the current or the refreshed look · send back with comments | approves, in the current look |
| The Architect says the story needs a change | send back to the Product Owner · build it anyway (the Architect then designs the whole story, with what cannot be met as a `high` risk) | sends it back once, then builds it anyway |
| The design takes decisions that are yours | build it like this · send back to the Architect | builds it like this |
| The design leaves a serious risk open | build it like this · send back to the Architect | has the risks designed out once, then builds it |
| The Developer (or QA) has a question | answer | tells the role to decide itself, twice |
| QA still finds bugs after N rounds | allow more rounds · deliver with open bugs | delivers with open bugs |
| The result did not pass the gate | try again, with an optional note | tries again, twice |
| The final checks did not pass | send back to the Developer | sends it back, twice |
| Accept the result? | accept and create the branch · send back with comments | accepts |
| Agent call limit reached | allow more calls | allows them once |
| Real agents go no further yet | create a branch with what is ready: analysis, story, mockups, the technical design, the code and the files | creates the branch |

Every question also offers **Abandon the run**.

## Full auto

Tick **Full auto** when you start a run, and your description is all it needs from you. The table
above says what it answers in your place (`FULL_AUTO` in `core/flow.py`).

- **Gates, reviewers and the Analyst's challenges work as always.** Nobody reads the advice of a
  reviewer before the end, though. Set it to `blocking` if its `high` findings should count.
- **It says so.** Documents and history mark these decisions with "(full auto)", and
  `06-delivery.md` lists all of them, next to the open bugs and the skipped checks.
- **A recommended answer is not your word.** The later passes of the Analyst are told that nobody
  was asked, and `KNOWLEDGE_BASE.md` never gives such an answer as a decision of yours.
- **It builds what you asked for, or nothing.** When the Analyst advises against an idea, it has to
  describe the story all the same. Only when the application does all of it already, it may say no a
  second time, and then the run waits for you.
- **It does not go round in circles.** The numbers in the table count for the whole run. After that
  the run waits for you, and once you have answered it goes on by itself.
- A [pause](#pauses) still needs you.

## Pauses

| Status | Cause | What you do |
|---|---|---|
| `paused` | usage limit of the Claude plan, or of the ChatGPT plan for a GPT model | **Resume** after the reset |
| `failed` | environment: setup, git, the application did not start, a file is locked | fix it, **Try again** |
| `running`, no worker | the worker was stopped or crashed | **Resume** |
| `stopped` | the next role is not connected to Claude yet | pick a simulated scenario |

A run goes on with the agent call that did not finish. Calls that did finish are kept, and an
interrupted one does not count as an attempt. The start checks begin again. A decision of yours that
was not carried out to its end is carried out again, and you are not asked twice.

## Files in the target repository

```
<target repository>/
├─ .agent-dev.toml
├─ KNOWLEDGE_BASE.md        what the code does not say by itself
├─ PRODUCT.md               goal and backlog
├─ DESIGN.md                how it looks
├─ SPEC.md                  how it behaves
├─ ARCHITECTURE.md          trust boundaries, rules and limits
├─ CODE_STANDARDS.md        how code is written here
└─ docs/specs/003-<feature>/
   ├─ 01-analysis.md       verdict, story with rules and examples, your answers, how it was checked
   ├─ 02-story.md          story, criteria, version and your approval
   ├─ mockups/*.html
   ├─ 03-tech-design.md    design, protections, limits, risks, sources, attacks and findings
   ├─ 04-development.md    the Developer's plan, what it did and which skills it read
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
test = "uv run pytest tests/unit tests/integration --junitxml={junit}"
run = "uv run uvicorn app:app --port {port}"
acceptance = "uv run pytest tests/acceptance --junitxml={junit}"

[paths]
acceptance_tests = ["tests/acceptance/**"]
copy = [".env.test"]
```

- **A repository without this file** is asked about at the start. The commands are proposed from
  `pyproject.toml` and `package.json` in the root and the folders right below it
  (`target/suggest.py`); you confirm them, change them or write `none`. The file goes on the branch of
  the run. A command that fails setup is asked about again.
- `{junit}` in `test` is where the results go, one by one. With it, the gate checks that every test of
  the Developer's plan ran and passed; without it, only that it is there.
- `paths.copy` names files that git does not have and the checks need. They are copied into the
  run's folder and never committed. The agents can read them.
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
| Analyst, when it challenges a result or keeps the knowledge base | read | nothing | `dontAsk` |
| Product Owner | read, write, edit, web search and fetch of found pages | `mockups/` | `dontAsk` |
| Product Owner, when it keeps the project files | read | nothing | `dontAsk` |
| Architect | read, web search and fetch | nothing | `dontAsk` |
| Architect, when it keeps CODE_STANDARDS.md | read, web search and fetch | nothing | `dontAsk` |
| Design attacker | read | nothing | `dontAsk`, or the sandbox of Codex |
| Developer | read, write, edit, shell, web search and fetch, skills | the clone, except acceptance tests, stage files, the kept files in its root, `.agent-dev.toml`, `.agent-dev/`, `.claude/` | `auto` |
| QA | read, write, edit, shell | acceptance tests, `screenshots/` | `auto` |
| Three reviewers | read | nothing | `dontAsk` |

The gates enforce what each role may write. Tool lists and permission modes take effect when a
role is connected to Claude. Today those are the Analyst, the Product Owner, the Architect, the
Developer, the story and design reviewers, and the design attacker.

## Limits

| Setting | Meaning | Default |
|---|---|---|
| `ANALYST_MIN_PASSES`, `ANALYST_MAX_PASSES` | passes of the Analyst's loop. A simulated run takes those of its scenario | 3 and 5 |
| `MAX_AGENT_CALLS` | agent calls per run before you are asked. Full auto allows as many again, once | 40 |
| `MAX_GATE_FIXES` | times an author may fix a rejected result, and its plan | 2 |
| `DEVELOPER_SKILLS` | `on`: the program names skills for the Developer to read | on |
| `MAX_DEV_QA_ROUNDS` | Developer-QA rounds before you are asked | 3 |
| `AGENT_TIMEOUT_MINUTES` | time limit of one agent call (used by real agents) | 45 |

A run without corrections takes 20 calls when three of four results are challenged: 3 passes of
the Analyst, 4 roles, the Developer's plan, 4 challenges with 3 answers, 1 update of the knowledge
base, 1 of the project files and 3 reviewers. The first run in a repository takes one more, for
`CODE_STANDARDS.md`.
