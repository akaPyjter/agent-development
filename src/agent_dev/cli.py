"""`agent-dev serve | advance <run> | demo`."""

from __future__ import annotations

import argparse
import shutil
import socket
import sys
from pathlib import Path

from agent_dev.config import ConfigError, load_settings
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
        else:
            demo(args.dir)
    except (ConfigError, KeyError) as error:
        sys.exit(str(error))
