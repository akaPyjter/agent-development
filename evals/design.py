"""Try the real design attacker and reviewer on designs with a known flaw, or the real Architect.

    uv run python evals/design.py                      every design in designs.toml
    uv run python evals/design.py sound phantom        some of them
    uv run python evals/design.py --author             the Architect on every story there
    uv run python evals/design.py --author impossible  on one of them
    uv run python evals/design.py --set DESIGN_ATTACKER_MODEL=gpt-6.2-sol

This asks Claude, and Codex when a model of your settings is one of OpenAI's, and uses your plan.
All that comes before the call under test is done by the simulated agents, on a copy of the example
app in a temporary folder. `--author` pays for the whole turn of the Architect: its own calls, the
attacker's and the reviewer's.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
import tomllib
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from analyst import prepare, stop_before
from story import build, changed

from agent_dev.agents.claude import ClaudeRunner
from agent_dev.agents.codex import CodexRunner
from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.config import from_openai, load_settings
from agent_dev.core import engine
from agent_dev.core.models import Decision, Review, Run, Status
from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext, check_findings
from agent_dev.stages.challenges import ChallengeList, numbered
from agent_dev.stages.story.contract import Story
from agent_dev.stages.tech_design.contract import TechDesign
from agent_dev.target.evidence import plain
from agent_dev.target.profile import load_profile

CASES = tomllib.loads((Path(__file__).parent / "designs.toml").read_text(encoding="utf-8"))
DESIGNS, STORIES = CASES["designs"], CASES["stories"]
STAGE = STAGES["tech_design"]


def approve(run: Run, stop_at: str = "") -> Run:
    """Approve the story, and go on until the run waits or would ask `stop_at`."""
    store = engine.open_store()
    store.add_decision(run.id, Decision(question_id=run.question.id, action="approve"))
    with stop_before(stop_at, "SimulatedRunner") if stop_at else nullcontext():
        engine.advance(run.id)
    return store.load(run.id)


def context(run: Run) -> StageContext:
    store = engine.open_store()
    return StageContext(run, store, load_profile(store.clone_dir(run.id)))


def ask(ctx: StageContext, who: str) -> AgentResult:
    """The call of the attacker or the reviewer, as the engine makes it."""
    settings = load_settings()
    attacks = who == "attacker"
    role = ROLES[STAGE.challenger if attacks else STAGE.reviewer]
    model = settings.model(role.job)
    request = AgentRequest(
        role=role,
        stage=STAGE.key,
        part="challenge" if attacks else "review",
        iteration=1,
        attempt=1,
        system_prompt=STAGE.challenge_prompt() if attacks else STAGE.review_prompt(),
        task=STAGE.challenge_task(ctx) if attacks else STAGE.review_task(ctx),
        output_model=ChallengeList if attacks else Review,
        cwd=ctx.clone,
        spec_dir=ctx.run.spec_dir,
        model=model,
        effort=settings.effort(role.job),
        timeout_seconds=settings.agent_timeout_seconds,
    )
    runner = CodexRunner() if from_openai(model) else ClaudeRunner(settings)
    return runner.run(request)


def named(case: dict[str, Any], *words: str) -> bool:
    said = plain(" ".join(words)).lower()
    return any(plain(word).lower() in said for word in case["expect"])


def attacked(case: dict[str, Any], ctx: StageContext, result: AgentResult) -> bool:
    found = numbered(ctx.clone, result.output)
    for key, c in found.asked.items():
        print(f"  {key} {c.severity}: {c.file}: {c.quote[:90]!r}\n     {c.challenge}")
        print(f"     -> {c.consequence}")
    for dropped in found.dropped:
        print(f"  removed, no such quote: {dropped}")
    if "expect" not in case:
        return not any(c.severity == "major" for c in found.asked.values())
    return any(named(case, c.quote, c.challenge, c.consequence) for c in found.asked.values())


def reviewed(case: dict[str, Any], ctx: StageContext, result: AgentResult) -> bool:
    found = check_findings(ctx.clone, result.output)
    for finding in found.findings:
        print(f"  {finding.severity}: {finding.file}: {finding.quote[:90]!r}")
        print(f"     {finding.comment}")
    for dropped in found.dropped:
        print(f"  removed, no such quote: {dropped}")
    if "expect" not in case:
        return not any(f.severity == "high" for f in found.findings)
    serious = [f for f in found.findings if f.severity != "low"]
    return any(named(case, f.quote, f.comment) for f in serious)


def judged(keys: list[str], folder: Path) -> bool:
    """One run up to the attack, then every design on it."""
    run = approve(build(folder, "architect"), stop_at="design_attacker")
    store = engine.open_store()
    design = store.load_output(run.id, STAGE.key, 1, TechDesign)
    results = []
    for key in keys:
        case = DESIGNS[key]
        ctx = context(run)
        store.save_output(run.id, STAGE.key, 1, changed(design, case))
        STAGE.write(ctx, 1)
        for who in case["ask"]:
            print(f"\n----- {key}, {who}: {case['title']}")
            started = time.monotonic()
            result = ask(ctx, who)
            check = attacked if who == "attacker" else reviewed
            results.append(check(case, ctx, result))
            print(
                f"{key}, {who}: {'right' if results[-1] else 'WRONG'}, "
                f"{time.monotonic() - started:.0f} s, {result.tokens_in} tokens in, "
                f"{result.tokens_out} out, ${result.cost_usd:.2f} at API prices"
            )
    return all(results)


def authored(key: str, folder: Path, out: Path | None) -> bool:
    """The turn of the Architect with real agents, on the story of the case."""
    case, store = STORIES[key], engine.open_store()
    run = build(folder, "architect")  # waits for the approval of the story
    ctx = context(run)
    story = store.load_output(run.id, "story", 1, Story)
    store.save_output(run.id, "story", 1, changed(story, case))
    STAGES["story"].write(ctx, 1)
    run.scenario = None  # from the approval on the agents are real
    store.save(run)
    run = approve(run)

    print(f"\n----- {key}: {case['title']}")
    for gate in (g for g in run.gates if g.stage == STAGE.key):
        for check in gate.failures:
            print(f"attempt {gate.attempt}: gate {gate.gate} failed: {check.name}: {check.detail}")
    calls = [call for call in run.usage if call.stage == STAGE.key]
    for call in calls:
        print(
            f"{call.role}: {call.task}: {call.model}, {call.seconds:.0f} s, "
            f"{call.tokens_in} tokens in, {call.tokens_out} out, ${call.cost_usd:.2f}"
        )
    clone = store.clone_dir(run.id)
    files = [clone / run.spec_dir / STAGE.document]
    files += [clone / name for name in ("ARCHITECTURE.md", "PRODUCT.md")]
    for path in (p for p in files if p.is_file()):
        if out:
            target = out / key / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        elif path.name == STAGE.document:
            print(f"\n{path.read_text('utf-8')}")

    design = store.load_output(run.id, STAGE.key, run.iterations.get(STAGE.key, 0), TechDesign)
    if not design or run.status == Status.FAILED:
        print(f"{key}: NOT FINISHED ({run.status}: {run.message})")
        return False
    kind = run.question.kind if run.question else str(run.status)
    ended = {"design_change": "story_needs_change", "design": "decide", "design_risk": "risky"}
    result = ended.get(kind, "ready" if kind == "handover" else kind)
    # what a protection says, without its number
    said = [f"{p.attack} {p.control} {p.where} {p.test}".lower() for p in design.protections]
    missing = [
        group[0]
        for group in case.get("protections", [])
        if not any(word in text for text in said for word in group)
    ]
    right = result in case["result"] and not missing
    print(
        f"{key}: {'right' if right else 'WRONG'}, {result}, {len(design.protections)} "
        f"protection(s){', none names: ' + ', '.join(missing) if missing else ''}, "
        f"{sum(call.seconds for call in calls):.0f} s, "
        f"${sum(call.cost_usd for call in calls):.2f} at API prices"
    )
    return right


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "cases",
        nargs="*",
        metavar="case",
        help=f"designs: {', '.join(DESIGNS)}; with --author stories: {', '.join(STORIES)}",
    )
    parser.add_argument("--author", action="store_true", help="run the real Architect")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--out", type=Path, help="folder for the files of --author")
    args = parser.parse_args()
    known = STORIES if args.author else DESIGNS
    if unknown := set(args.cases) - set(known):
        parser.error(f"no such case: {', '.join(unknown)}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        needed = ["DESIGN_ATTACKER_MODE=on", "DESIGN_REVIEWER_MODE=advisory"]
        prepare(folder, [*needed, *args.set])
        os.environ["AGENT_DEV_SIM_DELAY"] = "0"
        keys = args.cases or list(known)
        if args.author:
            results = [authored(key, folder / key, args.out) for key in keys]
            right = all(results)
        else:
            right = judged(keys, folder / "designs")
    sys.exit(0 if right else 1)


if __name__ == "__main__":
    main()
