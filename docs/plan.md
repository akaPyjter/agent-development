# Plan

Approved on 26 December 2026. Update the status here when a step is finished.

| Step | What becomes real | Status |
|---|---|---|
| 1 | the working skeleton, with simulated agents | **built** |
| 2 | Analyst and the connection to Claude | **built** |
| 3 | Product Owner and story reviewer | **built** |
| 4 | Architect and design reviewer | **built** |
| 5 | Developer, and CODE_STANDARDS.md of the Architect | **built** |
| 6 | QA and the Developer-QA loop | next |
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
- A run can be on full auto: then it asks nothing and needs only the description.
- The result is a local branch. Nothing is pushed.
- Reviewers advise at first.
- Roles become real in process order.
- Model and effort per role are set in `.env` or in the panel.
- Developer and QA work in turns. Every stage writes its own file into the target repository.
- Everything is written in English.
- The Analyst is a loop of three to five passes that decides itself when it is done. The strongest
  model makes the first and the last pass, another model each check in between.
- Only its first pass asks the user questions.
- The Analyst challenges the other roles, and they have to answer.
- It reads `KNOWLEDGE_BASE.md` in the target repository, creates it when there is none and keeps it
  up to date while a feature is built.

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

## Step 2: what was built

The connection to Claude, the Analyst as a loop, its challenges to the other roles, and the
knowledge base. [pipeline.md](pipeline.md) describes how they work. The first automated tests
(`tests/`, simulated agents only), `evals/analyst.py` for the real Analyst, and a fifth scenario,
`questions`.

Decided while building:

- **The strongest model is a setting, Opus 5.6 by default.** Fable 5.2 is stronger, but on a Pro
  plan every call to it is charged to usage credits. That is for the user to choose, on the
  Settings page.
- **A check only returns corrections, each with a quote from the code or the analysis.** The last
  pass decides on them and writes. Drafts that every pass rewrites get worse, not better, and a
  correction without proof is mostly noise.
- **One check is enough when it finds nothing serious.** A major correction needs the opinion of a
  second model, and a check can ask for one more look. At five passes the loop ends.
- **Every challenge gets an answer with a change or with a quote.** What the author turned down is
  shown to the user before the approval and in the delivery document.
- **Each stage is challenged once per run,** not in every Developer-QA round, and by default on
  another model than the authors use.
- **The knowledge base holds what the code does not say.** Agents propose entries, code writes
  them, and only when the quoted source exists. An overview of files is left out on purpose: it
  gets old and does not help agents.
- **A turn is a series of phases, each saved when it ends.** A pause or a crash never costs a
  finished call.
- **"Build it anyway" goes back to the Analyst,** which then describes the story. Without that the
  Product Owner had nothing to work from.
- **40 calls per run instead of 20.** A run without surprises takes 18, with challenges and
  knowledge updates, and one with a bug round 21.

Measured with the real Analyst on the example application (`evals/`), Opus 5.6 for the first and
last pass and Sonnet 5.6 for the check in between:

| Idea | Verdict | Passes | API price | Time |
|---|---|---|---|---|
| good | go | 3 | $0.57 | 110 s |
| pointless: the application does it already | do not build, after one question | 3 | $0.33 | 80 s |
| unclear | go, after three questions | 3 | $0.75 | 190 s |
| too big | eight parts, the first one described | 3 | $0.59 | 168 s |

Two more runs, with Sonnet 5.6 first and last and Haiku 5.5 as the first check, took four passes
($0.35 and $0.43). Haiku's major corrections went to Opus 5.5, which confirmed two and refuted one.
In one of these runs the repository had a knowledge base already: a note in it ("no cookies")
became the Analyst's first question, and an entry whose source was gone was removed.

The challenges and the knowledge update were tried on Sonnet 5.6 in a run whose other roles were
simulated. In four stages the Analyst raised 12 challenges, among them a highlight that nobody
would have seen and tests that a broken page would have passed. One was noise, and the prompt now
rules it out. A real Architect accepted what held and corrected its design. A challenge costs about
$0.11, an answer $0.16 and an update of the knowledge base $0.07.

Of the authors only the Architect has met a real challenge so far, so each of the next steps has to
look at the challenges of its role again.

## Changed after step 2

- **Full auto:** a box in the form for a new run. One table in `core/flow.py` holds the reply to
  every kind of question. Replies that lead back are limited per run, and what full auto chose is
  never written down as the user's word.
- When the Analyst advises against an idea, full auto has it built all the same, unless the
  application does it already. An earlier wording, "a version worth building", made the real Analyst
  invent changes that nobody had asked for.

## Step 3: what was built

The Product Owner and the story reviewer talk to Claude. [pipeline.md](pipeline.md#the-product-owner)
describes how they work. `evals/story.py` tries the reviewer on stories with a planted flaw, and a
sixth scenario, `parts`, shows an idea that is too big.

Decided while building:

- **The Product Owner asks you nothing.** Only the first pass of the Analyst asks; what is open in
  the story becomes an assumption, with what changes if it is wrong.
- **It searches the web and opens only what it found.** WebFetch refuses an address that neither a
  search nor you named, so a page cannot make the agent carry your code away in an address. What the
  task repeats from an agent does not count: a source that the gate turned down came back as a known
  page at first.
- **Every screen comes in two looks,** and you choose at approval. Full auto takes the current one.
- **PRODUCT.md, DESIGN.md and SPEC.md** are kept like the knowledge base: numbered entries with a
  checked source, written by code. SPEC.md grows only with what passing tests prove, and only with
  tests that the feature brought: those of earlier stories have the same numbers.
- **The project files have a call of their own,** on a cheaper model, so that the story call stays
  about the story.
- **Choosing the refreshed look is a source of its own.** Without that, DESIGN.md could not change
  what the code shows today. The first real run showed it: the example answers only added entries.
- **The story proves nothing about today.** DESIGN.md and SPEC.md take the code and your words, not
  a quote from the story or the mockups of the same run: nobody has built those yet.
- **SPEC.md follows the version you accept.** After a send-back the delivery writes its lines anew,
  because the tests behind the earlier ones may be gone.
- **A run without surprises takes 19 calls,** one more than before.

Measured on the example application, with Opus 5.6 and Sonnet 5.6 at medium effort:

| What | Model | API price | Time |
|---|---|---|---|
| Analyst: 3 passes | Opus, Sonnet | $0.62 | 93 s |
| Product Owner: story and mockups | Opus | $0.74 | 145 s |
| The Analyst's challenge and the answer | Sonnet, Opus | $0.65 | 70 s |
| Story reviewer | Opus | $0.24 | 21 s |
| Project files | Sonnet | $0.19 | 40 s |
| From the description to the approval, 8 calls | | $2.44 | 6 min |

- The reviewer caught all four planted flaws, the criterion that no test can check as `high`, and
  reported nothing `high` on the sound story, at $0.16 to $0.21 a story.
- The story of that run had 17 criteria for a filter with three choices: complete, but long, and each
  one costs work later. If it shows in the next steps, tighten `stages/story/standard.md`.

## Step 4: what was built

The Architect and the design reviewer talk to Claude, and a new role, the design attacker, can also
run on a GPT model through Codex CLI. [pipeline.md](pipeline.md#the-architect) describes how they
work. `ARCHITECTURE.md` in the target repository, `evals/design.py`, and a seventh scenario,
`design`.

Decided while building (the first three by the user):

- **One design, attacked by another model,** not two competing designs. Both run on command line
  sign-ins; no paid API and no Fable.
- **You are asked only about what is expensive to take back or stays dangerous:** a new library or
  service, a change of stored data, an open serious risk. Full auto builds it like that.
- **Holes that are there today are closed where the feature touches them.** The others go into the
  backlog.
- **Safety has to be proven.** Every entrance has a protection or a reason, every protection names
  attack, place and test, and QA writes that test. General words such as "robust" fail the gate.
- **A hundred times the use is what is designed for, today's is what is built.** Every limit is a
  number.
- **New libraries are checked by code** on deps.dev: real, not deprecated, no known hole, at least
  7 days old.
- **ARCHITECTURE.md costs no call:** the Architect's answer holds the entries, code writes them.
- **Codex is fenced in, and the fence is tried before every call.** Of the two sandboxes of Windows
  only MXC can narrow what is read. A stand-in model server ordered the real `codex exec` to break
  out, also with a hostile `.codex/config.toml` in the repository: nothing got out or was written.
- **"Build it anyway" goes back to the Architect** for a design of the whole story. Before, it led to
  the Developer with no steps.

Measured on the example application, with Opus 5.6 (the Architect at high effort, the others at
medium) and GPT 6.2 Sol as attacker. API prices are those of Claude: Codex counts against the
ChatGPT plan.

| Story of the Architect | Calls | Result | API price | Time |
|---|---|---|---|---|
| the filter | 4 | ready, 2 protections | $1.24 | 4 min |
| a choice to remember with nowhere to keep it | 1 | sent back, with two ways out | $0.31 | 30 s |
| the filter and an import from a web address | 4 | 6 protections; a decision for you (library and outside service) | $2.16 | 7 min |

- The attacker and the reviewer caught the three planted flaws (a value that reaches the page
  unchecked, a method that does not exist, a cache server nobody needs) and reported nothing serious
  on the sound design. An attack takes 35 to 55 s, a review 25 to 55 s and $0.21 to $0.36.
- The gate turned down a library that was 3 days old, and the Architect took an older one.
- The filter and the import were designed twice. The first time, the attacks led to changes for
  concurrent toggles, the size of a request and the number of stored tasks. The second import passed
  the gate at once, and its reviewer had no findings. The plan limit of Claude Pro had stopped the
  first one before the review.
- **The designs were long, longer than the code they describe.** After the prompt asked for brevity,
  the Architect's own text went from 21,000 to 14,000 characters for the filter, and from 25,000 to
  23,000 with the import. Step 5 will show whether the Developer gains from the length; if not, cut
  the form.
- For the import, some of the tests that the Architect asks for need a public web site. Step 6 has
  to say whether QA may use one.

## Step 5: what was built

The Developer talks to Claude, and the Architect keeps `CODE_STANDARDS.md` before it does.
[pipeline.md](pipeline.md#the-developer) describes how they work. `agent-dev doctor`, a question
about the commands of a repository without `.agent-dev.toml`, `[paths] copy`, `evals/development.py`
and an eighth scenario, `corrections`, where the gates send the Developer back.

Decided while building (the first three by the user):

- **The Developer plans before it codes** and accepts its own plan after attacking it. You see the
  plan, you do not approve it. Code checks what is checkable in it: reuse quoted, searches named,
  every criterion in a slice, a test that would catch a break, causes in a fix.
- **It reuses and keeps to `CODE_STANDARDS.md`,** which the Architect writes with sources, and
  which the reviewers read too.
- **It uses skills:** five short, reviewed copies of public skills, at most three per call, picked by
  the program. None is downloaded while a run works.
- **A check is not weakened silently.** A `noqa`, a skip, a removed test or a changed linter setting
  needs a reason that you see.
- **The fence around the shell is layers, not a wall,** and is tried on this computer before the
  first run with a new version of Claude Code. `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` could not be used:
  it forces the permission mode to `default`, and then no command runs. An API key goes to Claude
  Code through an `apiKeyHelper` instead.
- **A run without surprises takes 20 calls,** one more than before, and 21 the first time in a
  repository, for the standards.

## Next steps

On your own repository a run ends at the last role that is already real, so every step gives
something usable.

| Step | What becomes real | Done when |
|---|---|---|
| 6 | **QA and the loop:** Playwright CLI, new tests must fail on the old code (an import error does not count) | QA catches a planted bug and passes the correct version |
| 7 | **Code reviewer and delivery:** trial merge with the current base branch, secret scan, clone cleanup, automatic resume after a limit | a full run on `forex_forecast`, from description to accepted branch |

Later: a shorter path for small changes, Docker, pull requests, parallel runs.

## Patterns to reuse

| From | For |
|---|---|
| the `create-spec` skill (`references/`: spec template, checklist, test stacks) | the QA prompts |

## Risks that remain

- Nobody knows yet how much of a plan's limit a whole run uses, only what the run costs up to the
  design (above): about $4 to $5 at API prices. Every call shows its tokens
  and its price in the panel, and the call limit stops a run.
- The permission profiles of Codex are a beta feature. A new version may change them, and then the
  try before each call stops the run.
- Only the prompts keep code and names out of the web searches of the Analyst and the Product Owner.
- `auto` mode is not a hard barrier and Claude Code's sandbox does not work on native Windows.
  Until there is Docker, use trusted repositories only.
- On full auto nobody reads the story before the Developer, who has a shell, starts. The fence is
  the same on full auto, and nothing is pushed or merged without you. A hostile story would still
  get as far as the fence lets it.
- The guard reads command lines, not what programs do once they run. A test that the Developer writes
  runs when the program runs the tests.
- A program of yours that listens on `localhost` can be reached by a script that the Developer
  writes. The guard refuses the web commands (`curl`, `wget`, `Invoke-WebRequest`) to its port,
  after a trial in which a request of the Developer reached an application that was running beside
  it.
- The hardest part, the Developer-QA loop, runs with real agents only in step 6. Its commands, ports
  and gates already work.
