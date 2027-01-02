"""Run the target repository's commands and its application, and read test results."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from agent_dev.core.errors import EnvironmentFailure

COMMAND_TIMEOUT_SECONDS = 15 * 60
SERVER_START_SECONDS = 60
LOG_TAIL_LINES = 30

# The target repository's code runs on your machine. It gets these variables and no others,
# so API keys and tokens from your environment do not reach it.
ALLOWED_ENV = frozenset(
    "ALLUSERSPROFILE APPDATA COMMONPROGRAMFILES COMMONPROGRAMFILES(X86) COMPUTERNAME COMSPEC "
    "DRIVERDATA HOME HOMEDRIVE HOMEPATH LANG LC_ALL LOCALAPPDATA LOGONSERVER NUMBER_OF_PROCESSORS "
    "OS PATH PATHEXT PROCESSOR_ARCHITECTURE PROCESSOR_IDENTIFIER PROGRAMDATA PROGRAMFILES "
    "PROGRAMFILES(X86) PROGRAMW6432 PUBLIC SESSIONNAME SHELL SYSTEMDRIVE SYSTEMROOT TEMP TMP "
    "TMPDIR USER USERDOMAIN USERNAME USERPROFILE WINDIR "
    "HTTP_PROXY HTTPS_PROXY NO_PROXY SSL_CERT_FILE REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS "
    "UV_CACHE_DIR UV_LINK_MODE UV_OFFLINE UV_PYTHON UV_PYTHON_INSTALL_DIR".split()
)


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key.upper() in ALLOWED_ENV}
    # agent-dev runs from its own virtual environment, which must not leak into the target.
    own = Path(sys.prefix).resolve()
    for key in [k for k in env if k.upper() == "PATH"]:
        parts = env[key].split(os.pathsep)
        env[key] = os.pathsep.join(
            p for p in parts if p and not Path(p).resolve().is_relative_to(own)
        )
    return {**env, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8", **(extra or {})}


@dataclass(frozen=True)
class CommandResult:
    command: str
    exit_code: int | None  # None when the time limit was hit
    tail: str
    seconds: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def describe(self) -> str:
        if self.ok:
            return f"`{self.command}` passed in {self.seconds:.1f} s"
        code = "timed out" if self.exit_code is None else f"exit code {self.exit_code}"
        return f"`{self.command}` failed ({code})\n{self.tail}"


def _tail(log: Path) -> str:
    text = log.read_bytes().decode("utf-8", errors="replace")
    return "\n".join(text.splitlines()[-LOG_TAIL_LINES:])


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        if sys.platform == "win32":
            command = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
            subprocess.run(command, capture_output=True)
        else:
            process.kill()
    process.wait()


def run_command(
    command: str, cwd: Path, log: Path, env: dict[str, str] | None = None
) -> CommandResult:
    """Run a shell command. Output goes to a file, so a stray child cannot hang us on a pipe."""
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("wb") as out:
        process = subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            env=child_env(env),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            exit_code: int | None = process.wait(COMMAND_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            exit_code = None
    return CommandResult(command, exit_code, _tail(log), time.monotonic() - started)


def free_port() -> int:
    """A port nothing listens on, so checks cannot reach your own running application."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def listening_ports() -> frozenset[int]:
    """The TCP ports that programs of this computer listen on (Windows only)."""
    if sys.platform != "win32":
        return frozenset()
    listed = subprocess.run(["netstat", "-an"], capture_output=True, check=True, timeout=60)
    ports = set()
    for line in listed.stdout.decode("ascii", errors="replace").splitlines():
        fields = line.split()
        # netstat names the state in the language of Windows: a listener is the one without a peer
        if len(fields) >= 3 and fields[0] == "TCP" and fields[2] in ("0.0.0.0:0", "[::]:0"):
            ports.add(int(fields[1].rsplit(":", 1)[1]))
    return frozenset(ports)


def _answers(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(url, timeout=2).close()
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False
    return True


@contextmanager
def app_server(command: str, cwd: Path, port: int, log: Path) -> Iterator[str]:
    """Start the target application and stop its whole process tree afterwards."""
    url = f"http://127.0.0.1:{port}"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("wb") as out:
        process = subprocess.Popen(
            command.replace("{port}", str(port)),
            shell=True,
            cwd=cwd,
            env=child_env({"PORT": str(port), "AGENT_DEV_PORT": str(port)}),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + SERVER_START_SECONDS
            while not _answers(url):
                if process.poll() is not None or time.monotonic() > deadline:
                    raise EnvironmentFailure(f"The application did not start:\n{_tail(log)}")
                time.sleep(0.3)
            yield url
        finally:
            kill_tree(process)


@dataclass(frozen=True)
class CaseResult:
    name: str
    status: str  # passed | failed | error | skipped
    message: str = ""
    classname: str = ""  # most test runners put the file there

    @property
    def test(self) -> str:
        """The test behind the result: without parameters, and apart from others of that name."""
        name = re.sub(r"^([^\s\[]+)\[.*\]$", r"\1", self.name)
        return f"{self.classname} {name}".strip()


def read_junit(path: Path) -> list[CaseResult]:
    root = ElementTree.parse(path).getroot()
    cases = []
    for case in root.iter("testcase"):
        status, message = "passed", ""
        for tag, name in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            if (child := case.find(tag)) is not None:
                status, message = name, (child.get("message") or "")[:400]
                break
        name, classname = case.get("name") or "", case.get("classname") or ""
        cases.append(CaseResult(name, status, message, classname))
    return cases


_job: int | None = None  # the job of `kill_children_on_exit`, on Windows


def child_processes() -> set[int]:
    """The processes that this one started, directly or not, and that still run (Windows only)."""
    if _job is None:
        return set()
    import ctypes
    from ctypes import wintypes

    class ProcessIdList(ctypes.Structure):
        _fields_ = [
            ("assigned", wintypes.DWORD),
            ("listed", wintypes.DWORD),
            ("ids", ctypes.c_size_t * 4096),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.QueryInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    found = ProcessIdList()
    basic_process_id_list = 3
    if not kernel32.QueryInformationJobObject(
        _job, basic_process_id_list, ctypes.byref(found), ctypes.sizeof(found), None
    ):
        return set()
    return set(found.ids[: found.listed]) - {os.getpid()}


def stop_processes(pids: set[int]) -> int:
    """End these processes. Returns how many were ended."""
    if not pids or sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    terminate, stopped = 0x0001, 0
    for pid in pids:
        if handle := kernel32.OpenProcess(terminate, False, pid):
            stopped += bool(kernel32.TerminateProcess(handle, 1))
            kernel32.CloseHandle(handle)
    return stopped


def kill_children_on_exit() -> None:
    """Windows: put this process in a job, so its children die with it, even if it is killed."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_ulonglong)
            for name in ("reads", "writes", "others", "read_bytes", "write_bytes", "other_bytes")
        ]

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE

    kill_on_job_close, extended_limit_information = 0x2000, 9
    job = kernel32.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = kill_on_job_close
    ok = job and kernel32.SetInformationJobObject(
        job, extended_limit_information, ctypes.byref(limits), ctypes.sizeof(limits)
    )
    if not ok or not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        print(f"warning: child processes may outlive this one ({ctypes.get_last_error()})")
        return
    global _job
    _job = job
    # The handle is never closed on purpose: Windows closes it when this process ends.
