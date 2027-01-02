"""Try the real story reviewer on stories with a known flaw, or the real Product Owner.

    uv run python evals/story.py                     every story in stories.toml
    uv run python evals/story.py sound untestable    some of them
    uv run python evals/story.py --author            the Product Owner on a ready analysis
    uv run python evals/story.py --set STORY_REVIEWER_MODEL=claude-sonnet-5-6

This asks Claude and uses your plan or your API key. All that comes before the call under test is
done by the simulated agents, on a copy of the example app in a temporary folder: a story costs one
call of the reviewer. `--author` pays for the whole turn of the Product Owner.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

from analyst import prepare, stop_before

from agent_dev.agents.claude import ClaudeRunner
from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest
from agent_dev.cli import demo
from agent_dev.config import load_settings
from agent_dev.core import engine
from agent_dev.core.models import Review, Run, Status
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.base import StageContext, check_findings
from agent_dev.stages.story.contract import Story
from agent_dev.target.evidence import plain
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import git

STORIES = tomllib.loads((Path(__file__).parent / "stories.toml").read_text(encoding="utf-8"))
BASE = STORIES.pop("base")
EXAMPLE = tomllib.loads((EXAMPLES_DIR / "filter-tasks" / "feature.toml").read_text("utf-8"))
# no commands, so that the start checks have nothing to wait for
PROFILE = '[commands]\n\n[demo]\nreference_feature = "filter-tasks"\n'


def build(repo: Path, stop_at: str) -> Run:
    """A run on simulated agents, stopped where the call under test would come."""
    demo(str(repo))
    (repo / ".agent-dev.toml").write_text(PROFILE, encoding="utf-8")
    git(repo, "commit", "--quiet", "--all", "-m", "No commands")
    description = EXAMPLE["description"].strip()
    run = engine.new_run(str(repo), EXAMPLE["name"], description, "happy")
    with stop_before(stop_at, "SimulatedRunner"):
        engine.advance(run.id)
    return engine.open_store().load(run.id)


def exchange(value: Any, old: str, new: str) -> Any:
    match value:
        case str():
            return value.replace(old, new)
        case list():
            return [exchange(item, old, new) for item in value]
        case dict():
            return {key: exchange(item, old, new) for key, item in value.items()}
    return value


def changed(result: Any, case: dict[str, Any]) -> Any:
    """A result of a stage as a case changes it: a story with a flaw, or a design with one."""
    data = result.model_dump()
    before = json.dumps(data)
    for old, new in case.get("replace", []):
        data = exchange(data, old, new)
    for key, words in case.get("remove", {}).items():
        data[key] = [item for item in data[key] if words not in json.dumps(item)]
    for key, items in case.get("add", {}).items():
        data[key] = [*data[key], *items]
    data |= case.get("set", {})
    if json.dumps(data) == before and {"replace", "remove", "add", "set"} & case.keys():
        raise ValueError(f"{case.get('title', 'base')}: there is nothing to change")
    return type(result).model_validate(data)


def planted(story: Story, case: dict[str, Any]) -> Story:
    """The story with the flaw of the case."""
    return changed(changed(story, BASE), case)


def review(run: Run, case: dict[str, Any], story: Story, mockups: dict[Path, str]) -> tuple:
    store = engine.open_store()
    ctx = StageContext(run, store, load_profile(store.clone_dir(run.id)))
    stage = STAGES["story"]
    for path, html in mockups.items():
        for old, new in case.get("mockup", []):
            if old not in html:
                raise ValueError(f"{case['title']}: {path.name} has no {old!r}")
            html = html.replace(old, new)
        path.write_text(html, encoding="utf-8", newline="\n")
    store.save_output(run.id, stage.key, 1, planted(story, case))
    stage.write(ctx, 1)
    settings, role = load_settings(), ROLES[stage.reviewer]
    request = AgentRequest(
        role=role,
        stage=stage.key,
        part="review",
        iteration=1,
        attempt=1,
        system_prompt=stage.review_prompt(),
        task=stage.review_task(ctx),
        output_model=Review,
        cwd=ctx.clone,
        spec_dir=run.spec_dir,
        model=settings.model(role.job),
        effort=settings.effort(role.job),
        timeout_seconds=settings.agent_timeout_seconds,
    )
    result = ClaudeRunner(settings).run(request)
    return check_findings(ctx.clone, result.output), result


def judge(case: dict[str, Any], found: Review) -> bool:
    if not (wanted := case.get("expect")):
        return not any(f.severity == "high" for f in found.findings)
    levels = case.get("severity", ["high", "medium"])
    return any(
        f.severity in levels
        and any(word.lower() in plain(f"{f.quote} {f.comment}").lower() for word in wanted)
        for f in found.findings
    )


def reviews(keys: list[str], run: Run) -> bool:
    store = engine.open_store()
    story = store.load_output(run.id, "story", 1, Story)
    spec = store.clone_dir(run.id) / run.spec_dir
    mockups = {path: path.read_text("utf-8") for path in (spec / "mockups").rglob("*.html")}
    results = []
    for key in keys:
        case, started = STORIES[key], time.monotonic()
        found, result = review(run, case, story, mockups)
        results.append(judge(case, found))
        print(f"\n----- {key}: {case['title']}")
        for finding in found.findings:
            print(f"  {finding.severity}: {finding.file}: {finding.quote[:100]!r}")
            print(f"     {finding.comment}")
        for dropped in found.dropped:
            print(f"  removed, no such quote: {dropped}")
        print(
            f"{key}: {'right' if results[-1] else 'WRONG'}, {len(found.findings)} finding(s), "
            f"${result.cost_usd:.2f} at API prices, {time.monotonic() - started:.0f} s, "
            f"{result.model}"
        )
    return all(results)


def author(run: Run, out: Path | None) -> bool:
    """The turn of the Product Owner with real agents, from the simulated analysis on."""
    store = engine.open_store()
    run.scenario = None
    store.save(run)
    engine.advance(run.id)
    run = store.load(run.id)
    clone = store.clone_dir(run.id)
    for gate in (g for g in run.gates if g.stage == "story"):
        for check in gate.failures:
            print(f"attempt {gate.attempt}: gate {gate.gate} failed: {check.name}: {check.detail}")
    for call in (c for c in run.usage if c.stage == "story"):
        print(f"{call.role}: {call.task}: {call.model}, ${call.cost_usd:.2f}, {call.seconds:.0f} s")
    files = [clone / name for name in ("PRODUCT.md", "DESIGN.md", "SPEC.md")]
    files += [clone / run.spec_dir / "02-story.md"]
    files += sorted((clone / run.spec_dir / "mockups").rglob("*.html"))
    for path in (p for p in files if p.is_file()):
        if out:
            target = out / path.relative_to(clone)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        elif path.suffix == ".md":
            print(f"\n----- {path.name}\n\n{path.read_text('utf-8')}")
    total = sum(call.cost_usd for call in run.usage)
    ready = run.status == Status.WAITING and run.question.kind == "approval"
    outcome = "ready for approval" if ready else f"{run.status}: {run.message or run.question}"
    print(f"\nProduct Owner: {outcome}, ${total:.2f} at API prices")
    return ready


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("stories", nargs="*", metavar="story", help=f"of: {', '.join(STORIES)}")
    parser.add_argument("--author", action="store_true", help="run the real Product Owner")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--out", type=Path, help="folder for the files of --author")
    args = parser.parse_args()
    if unknown := set(args.stories) - set(STORIES):
        parser.error(f"no such story: {', '.join(unknown)}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        build_settings = ["ANALYST_CHALLENGE_MODE=on", "STORY_REVIEWER_MODE=advisory"]
        prepare(folder, [*build_settings, *args.set])
        os.environ["AGENT_DEV_SIM_DELAY"] = "0"
        if args.author:
            right = author(build(folder / "author", "product_owner"), args.out)
        else:
            run = build(folder / "review", "story_reviewer")
            right = reviews(args.stories or list(STORIES), run)
    sys.exit(0 if right else 1)


if __name__ == "__main__":
    main()
