"""The system's folder dialog. The panel runs on your own machine, so it can open one for you.

A web page cannot do this itself: a browser never tells it the path of a folder you pick.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

TITLE = "Choose a git repository"
TIMEOUT_SECONDS = 10 * 60
_only_one = threading.Lock()


class DialogError(Exception):
    pass


def choose_folder(current: str) -> str | None:
    """The folder you picked, or None when you closed the dialog. Blocks until then."""
    if not _only_one.acquire(blocking=False):
        raise DialogError("A folder dialog is already open. Look for it on your taskbar.")
    try:
        # A process of its own: Tk wants the main thread, and the panel answers in others.
        result = subprocess.run(
            [sys.executable, "-m", "agent_dev.web.folder_dialog", current],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise DialogError("The folder dialog was open too long and was closed.") from error
    finally:
        _only_one.release()
    if result.returncode != 0:
        reason = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise DialogError(f"The folder dialog could not be opened: {reason}. Type the path.")
    chosen = result.stdout.strip()
    return str(Path(chosen)) if chosen else None


def _start_folder(current: str) -> Path:
    """Where the dialog opens: the folder in the form, or the nearest one that exists."""
    if current:
        path = Path(current).expanduser()
        for candidate in (path, *path.parents):
            if candidate.is_dir():
                return candidate
    return Path.home()


def main(current: str) -> None:
    import tkinter
    from tkinter import filedialog

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled screens
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # or the dialog may open behind the browser
    chosen = filedialog.askdirectory(
        parent=root, initialdir=_start_folder(current), title=TITLE, mustexist=True
    )
    root.destroy()
    sys.stdout.reconfigure(encoding="utf-8")
    print(chosen or "")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
