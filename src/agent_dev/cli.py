"""`agent-dev serve | advance <run> | demo | doctor`."""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from agent_dev.config import ConfigError, load_settings
from agent_dev.core.errors import EnvironmentFailure, PlanLimitReached
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.target.commands import kill_children_on_exit


def serve(port: int | None) -> None:
    import uvicorn

    from agent_dev.web.app import create_app

    port = port or load_settings().panel_port
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(f"Port {port} is already in use. Set PANEL_PORT or pass --port.")
    print(f"agent-dev panel: http://127.0.0.1:{port}  (Ctrl+C stops it)", flush=True)
    uvicorn.run(create_app(port), host="127.0.0.1", port=port, log_level="warning")


def advance(run_id: int) -> None:
    from agent_dev.core.engine import advance as advance_run

    kill_children_on_exit()
    advance_run(run_id)


def _version_of(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        return "not found"
    return subprocess.run([path, "--version"], capture_output=True, text=True).stdout.strip()


def doctor() -> None:
    """Are the tools there, and does the fence around an agent's shell hold?"""
    from agent_dev.agents import fence

    kill_children_on_exit()
    settings = load_settings()
    for tool in ("git", "uv", "node"):
        print(f"{tool}: {_version_of(tool)}")
    version = fence.claude_version()
    old = "  (too old for auto mode from 16 February 2027: update it)"
    print(f"Claude Code: {version}{old if fence.too_old(version) else ''}")
    model = settings.model("FENCE_PROBE")
    print(f"Trying the fence around the shell with {model}: one cheap call.", flush=True)
    report = fence.probe(settings)
    fence.save(settings.workspace_dir, report)
    print(report.text())
    sys.exit(0 if report.passed else 1)


def demo(directory: str | None) -> None:
    """Copy the example app into a new git repository that runs can work on."""
    from agent_dev.target.workspace import git

    if directory:
        target = Path(directory).expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            sys.exit(f"{target} is not empty.")
    else:
        base = load_settings().workspace_dir / "demo"
        target, number = base / "todo-app", 2
        while target.exists():
            target, number = base / f"todo-app-{number}", number + 1

    source = EXAMPLES_DIR / "todo-app"
    skip = shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", ".ruff_cache")
    shutil.copytree(source, target, ignore=skip, dirs_exist_ok=True)
    for path in target.rglob("*"):
        if path.is_file():
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    git(target, "init", "--quiet", "--initial-branch", "main")
    git(target, "config", "core.autocrlf", "input")
    if not git(target, "config", "user.name", check=False).stdout.strip():
        git(target, "config", "user.name", "agent-dev")
        git(target, "config", "user.email", "agent-dev@localhost")
    git(target, "add", "--all")
    git(target, "commit", "--quiet", "-m", "Initial todo app")
    print(f"Example app created in {target}")
    print("Start the panel with `uv run agent-dev serve` and open a new run.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent-dev", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve_parser = commands.add_parser("serve", help="start the panel on 127.0.0.1")
    serve_parser.add_argument("--port", type=int)
    advance_parser = commands.add_parser("advance", help="work on a run until it needs you")
    advance_parser.add_argument("run", type=int)
    commands.add_parser("doctor", help="check the tools and try the fence around the shell")
    demo_parser = commands.add_parser("demo", help="create the example app as a git repository")
    demo_parser.add_argument("--dir", help="an empty or new folder")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "serve":
            serve(args.port)
        elif args.command == "advance":
            advance(args.run)
        elif args.command == "doctor":
            doctor()
        else:
            demo(args.dir)
    except (ConfigError, KeyError, EnvironmentFailure, PlanLimitReached) as error:
        sys.exit(str(error))
