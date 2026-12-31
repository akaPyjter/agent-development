"""Try the real Analyst on ideas whose right verdict is known.

    uv run python evals/analyst.py                 every idea in ideas.toml
    uv run python evals/analyst.py good unclear    some of them
    uv run python evals/analyst.py good --set ANALYST_MODEL=claude-sonnet-5-6

This asks Claude and uses your plan or your API key. It works on copies of the example app in a
temporary folder, takes the models from your settings and answers questions with what the Analyst
recommends. A run ends before the Product Owner, so you pay for the Analyst alone. The analysis and
the knowledge base of each idea are printed or, with `--out`, saved.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from agent_dev import config
from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.cli import demo
from agent_dev.core import engine
from agent_dev.core.errors import EnvironmentFailure
from agent_dev.core.models import Decision, Run, Status
from agent_dev.stages.analysis.contract import AnalysisPass
from agent_dev.target.workspace import git

IDEAS = tomllib.loads((Path(__file__).parent / "ideas.toml").read_text(encoding="utf-8"))


def prepare(folder: Path, changes: list[str]) -> None:
    """Your settings, with another place for the runs."""
    values = config.read_values() | dict(change.split("=", 1) for change in changes)
    values["WORKSPACE_DIR"] = (folder / "ws").as_posix()
    if key := config.api_key():
        os.environ["ANTHROPIC_API_KEY"] = key
    file = folder / "env"
    file.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    os.environ["AGENT_DEV_ENV_FILE"] = str(file)


@contextmanager
def stop_before(role: str, runner: str) -> Iterator[None]:
    """A run stops where it would ask this role. `runner`: the one that the engine uses for it."""
    original = getattr(engine, runner)

    class Stopping(original):
        def run(self, request: AgentRequest) -> AgentResult:
            if request.role.key == role:
                raise EnvironmentFailure(f"the eval stops before the {request.role.title}")
            return super().run(request)

    setattr(engine, runner, Stopping)
    try:
        yield
    finally:
        setattr(engine, runner, original)


def analyse(idea: dict[str, str], repo: Path) -> Run:
    demo(str(repo))
    # without commands the start checks have nothing to wait for
    (repo / ".agent-dev.toml").write_text("[commands]\n", encoding="utf-8")
    git(repo, "commit", "--quiet", "--all", "-m", "No commands")
    run = engine.new_run(str(repo), idea["name"], idea["description"].strip(), None)
    store = engine.open_store()
    while True:
        with stop_before("product_owner", "ClaudeRunner"):
            engine.advance(run.id)
        run = store.load(run.id)
        if run.status != Status.WAITING or run.question.kind != "questions":
            return run
        for field in run.question.fields:
            print(f"  {field.id} {field.text}\n     {field.options}\n     -> {field.default}")
        store.add_decision(run.id, Decision(question_id=run.question.id, action="answer"))


def report(key: str, idea: dict[str, object], run: Run, out: Path | None) -> bool:
    store = engine.open_store()
    count = run.iterations.get("analysis", 0)
    passes = [store.load_output(run.id, "analysis", n, AnalysisPass) for n in range(1, count + 1)]
    if not passes or not passes[-1].final:
        print(f"{key}: NOT FINISHED ({run.status}: {run.message or run.question.title})")
        return False
    verdict, asked = passes[-1].final.verdict, bool(passes[0].draft.questions)
    right = verdict == idea.get("verdict", verdict) and asked == idea.get("asks", asked)
    clone = store.clone_dir(run.id)
    texts = [clone / run.spec_dir / "01-analysis.md", clone / "KNOWLEDGE_BASE.md"]
    for file in (path for path in texts if path.is_file()):
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{key}-{file.name}").write_text(file.read_text("utf-8"), encoding="utf-8")
        else:
            print(f"\n----- {file.name}\n\n{file.read_text('utf-8')}")
    print(
        f"{key}: {'right' if right else 'WRONG'}, {verdict}{', asked first' if asked else ''}, "
        f"{len(passes)} passes on {', '.join(one.model for one in passes)}, "
        f"${sum(call.cost_usd for call in run.usage):.2f} at API prices, "
        f"{sum(call.seconds for call in run.usage):.0f} s"
    )
    return right


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("ideas", nargs="*", metavar="idea", help=f"of: {', '.join(IDEAS)}")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--out", type=Path, help="folder for the documents")
    args = parser.parse_args()
    if unknown := set(args.ideas) - set(IDEAS):
        parser.error(f"no such idea: {', '.join(unknown)}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        prepare(folder, args.set)
        results = [
            report(key, IDEAS[key], analyse(IDEAS[key], folder / key), args.out)
            for key in args.ideas or IDEAS
        ]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
