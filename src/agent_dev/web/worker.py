"""Start a worker process. It outlives the panel."""

from __future__ import annotations

import os
import subprocess
import sys

from agent_dev.core.store import Store
from agent_dev.paths import PROJECT_ROOT
from agent_dev.target.commands import child_env


def spawn_worker(store: Store, run_id: int) -> None:
    own = {k: v for k, v in os.environ.items() if k.startswith("AGENT_DEV_")}
    env = child_env({**own, "PYTHONUNBUFFERED": "1"})
    flags = 0
    if sys.platform == "win32":
        # no console and its own group: closing the panel's window does not stop the worker
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    with (store.run_dir(run_id) / "worker.log").open("ab") as log:
        subprocess.Popen(
            [sys.executable, "-m", "agent_dev", "advance", str(run_id)],
            cwd=PROJECT_ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )
