"""The fence around the shell of an agent: a hook that sees each command and file write first.

Claude Code has no sandbox on native Windows, so this is one layer next to auto mode and the blocks
in its settings, and not a wall. It refuses what building a feature never needs: changing git, the
network beyond this computer, the programs that already ran on it, files outside the clone,
packages that are not the project's, stopping processes by name and changing the system. A
repository you run on still has to be one that you trust.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agent_dev.target.commands import free_port

SCRATCH = ".agent-dev/tmp/"  # where an agent may put files of its own, such as test results

# --- the rules ---

_GIT_READS = frozenset(
    "status diff log show blame ls-files ls-tree cat-file rev-parse rev-list merge-base describe "
    "shortlog grep check-ignore name-rev for-each-ref show-ref branch version help".split()
)
_GIT_HARMLESS = ("--no-pager", "-P", "--literal-pathspecs", "--no-optional-locks")
_GIT_BRANCH_CHANGES = re.compile(
    r"^-(?!-).*[dDmMcCfu]|^--(delete|move|copy|force|set-upstream|unset-upstream|edit-description)"
)
_GIT_BRANCH_LISTS = ("--list", "-l", "--contains", "--merged", "--no-merged")

_REMOTE_TOOLS = frozenset(
    "ssh scp sftp ftp telnet nc ncat socat nslookup dig ping tracert traceroute resolve-dnsname "
    "test-netconnection start-bitstransfer certutil bitsadmin".split()
)
_CURL_VALUES = frozenset(
    "-o --output -H --header -d --data --data-raw --data-binary --data-urlencode --json -X "
    "--request -A --user-agent -u --user -F --form -T --upload-file -w --write-out -m --max-time "
    "--connect-timeout --retry --retry-delay -b --cookie -c --cookie-jar -e --referer -r --range "
    "-D --dump-header --stderr".split()
)
_CURL_ELSEWHERE = frozenset(
    "-x --proxy --preproxy --connect-to --resolve -K --config --socks4 --socks5 "
    "--socks5-hostname".split()
)
_WGET_VALUES = frozenset(
    "-O --output-document -o --output-file -P --directory-prefix --header --post-data --post-file "
    "-t --tries -T --timeout -U --user-agent".split()
)
_WGET_ELSEWHERE = frozenset("-i --input-file -e --execute".split())
_PS_SWITCHES = frozenset(
    "-usebasicparsing -passthru -skipcertificatecheck -skiphttperrorcheck -disablekeepalive "
    "-verbose -debug -noproxy -resume".split()
)

_INSTALLERS = frozenset("winget choco scoop apt apt-get brew dpkg gem cargo go msiexec".split())
_SYSTEM_TOOLS = frozenset(
    "setx schtasks netsh shutdown restart-computer stop-computer format diskpart bcdedit takeown "
    "icacls sudo runas su set-executionpolicy crontab systemctl launchctl new-service set-service "
    "restart-service stop-service start-service register-scheduledtask chown".split()
)
_SHELLS = ("bash", "sh", "zsh", "dash", "cmd", "powershell", "pwsh")
_WRAPPERS = ("env", "time", "nohup", "nice", "command", "builtin", "exec", "xargs", "winpty")
_WRITERS = frozenset(
    "cp mv tee touch mkdir rm rmdir ln mklink copy move copy-item move-item new-item remove-item "
    "set-content out-file add-content del erase ren rename-item".split()
)
_WALKERS = ("find", "du", "tree", "ls")
_MOVES = ("cd", "chdir", "pushd", "set-location", "push-location", "sl")

# --- paths ---

_HOME = re.compile(
    r"^~($|[/\\])|\$\{?HOME\b|\$\{?env:(USERPROFILE|HOME|HOMEPATH|APPDATA|LOCALAPPDATA)\b|"
    r"%(USERPROFILE|HOMEPATH|APPDATA|LOCALAPPDATA)%",
    re.IGNORECASE,
)
_NOWHERE = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/stdin", "nul", "$null")
_SYSTEM_ROOTS = ("/etc", "/usr", "/root", "/proc", "/sys", "/var", "/tmp", "/opt", "/home")
_MOUNT = re.compile(r"^/(?:cygdrive/|mnt/)?([A-Za-z])/(.*)$")  # Git Bash and WSL: /c/Users

_NO_PACKAGE = (
    "would download and run a package that the project does not name. Add it to the project first "
    "(`uv add`, `npm install -D`), so that the design and the gate see it."
)
_NOT_GLOBAL = "Nothing is installed for the whole computer: install into the project."


# --- reading a command line ---


@dataclass
class _Part:
    """One simple command of a line."""

    words: list[str] = field(default_factory=list)
    redirects: list[str] = field(default_factory=list)  # the files it reads from or writes to
    piped: bool = False  # it reads what the command before it wrote


def _quoted(line: str, start: int, powershell: bool) -> tuple[str, int, list[str]]:
    """The text between quotes, where it ends, and the commands that it runs: `"$(...)"`."""
    quote, index, text, inner = line[start], start + 1, [], []
    escape, escaped = ("`", None) if powershell else ("\\", ('"', "\\", "$", "`"))
    while index < len(line) and line[index] != quote:
        following = line[index + 1 : index + 2]
        if (
            quote == '"'
            and line[index] == escape
            and following
            and following in (escaped or following)
        ):
            text.append(following)
            index += 2
        elif quote == '"' and line[index] == "`":  # bash runs what backticks hold
            close = line.find("`", index + 1)
            close = len(line) if close < 0 else close
            inner.append(line[index + 1 : close])
            text.append(line[index : close + 1])
            index = close + 1
        elif quote == '"' and line[index : index + 2] == "$(":
            depth, end = 1, index + 2
            while end < len(line) and depth:
                depth += {"(": 1, ")": -1}.get(line[end], 0)
                end += 1
            inner.append(line[index + 2 : end - 1])
            text.append(line[index:end])
            index = end
        else:
            text.append(line[index])
            index += 1
    return "".join(text), index + 1, inner


def _parse(line: str, powershell: bool = False) -> list[_Part]:
    """The simple commands of a line of bash or PowerShell, each as its words.

    Not a shell: it only has to see every command and path. Where it cannot, it sees too much
    rather than too little, and the agent is told to write the command more plainly.
    """
    parts: list[_Part] = []
    part = _Part()
    word: str | None = None
    redirect = False
    waiting: list[tuple[str, bool]] = []  # heredocs that start after this line
    index, end = 0, len(line)

    def end_word() -> None:
        nonlocal word, redirect
        if word is not None:
            (part.redirects if redirect else part.words).append(word)
            word, redirect = None, False

    def end_part(piped: bool = False) -> None:
        nonlocal part, redirect
        end_word()
        if part.words or part.redirects:
            parts.append(part)
        part, redirect = _Part(piped=piped), False

    while index < end:
        char, following = line[index], line[index + 1 : index + 2]
        if char in "'\"":
            text, index, inner = _quoted(line, index, powershell)
            word = (word or "") + text
            for command in inner:
                parts += _parse(command, powershell)
            continue
        if char == "@" and following in ("'", '"') and line[index + 2 : index + 3] in "\r\n":
            close = line.find(f"\n{following}@", index + 2)  # a PowerShell here-string is text
            word, index = (word or "") + "<text>", end if close < 0 else close + 3
            continue
        if char == ("`" if powershell else "\\") and following == "\n":
            index += 2  # the line goes on
            continue
        # PowerShell escapes with a backtick, and a backslash is part of a path
        if (powershell and char == "`" and following) or (
            not powershell and char == "\\" and following in ("'", '"', " ")
        ):
            word, index = (word or "") + following, index + 2
            continue
        if char == "#" and word is None:
            newline = line.find("\n", index)
            index = end if newline < 0 else newline
            continue
        if char == "<" and line[index : index + 2] == "<<" and line[index + 2 : index + 3] != "<":
            match = re.compile(r"<<(-?)\s*(['\"]?)(\w+)\2").match(line, index)
            if match:
                end_word()
                waiting.append((match[3], bool(match[1])))
                index = match.end()
                continue
        if char in "<>":
            if word is not None and (word.isdigit() or word == "*"):
                word = None  # the stream number of `2>`
            end_word()
            index += 1
            while line[index : index + 1] in ("<", ">"):
                index += 1
            if line[index : index + 1] == "&":  # `2>&1` joins two streams, no file
                index += 1
                while line[index : index + 1].isdigit() or line[index : index + 1] == "-":
                    index += 1
            else:
                redirect = True
            continue
        if char == "{" and word is not None:  # `${HOME}`, `HEAD@{1}`
            close = line.find("}", index)
            close = end - 1 if close < 0 else close
            word, index = word + line[index : close + 1], close + 1
            continue
        if char == "\n":
            end_part()
            index += 1
            while waiting:  # the text of a heredoc is not a command, unless a shell reads it
                delimiter, tabs = waiting.pop(0)
                body: list[str] = []
                while index < end:
                    newline = line.find("\n", index)
                    newline = end if newline < 0 else newline
                    text, index = line[index:newline].rstrip("\r"), newline + 1
                    if (text.lstrip("\t") if tabs else text) == delimiter:
                        break
                    body.append(text)
                if parts and _command(parts[-1].words)[1] in _SHELLS:
                    parts += _parse("\n".join(body), powershell)
            continue
        if char in " \t\r":
            end_word()
        elif char == "|":
            end_part(piped=following != "|")
            index += 1 if following in ("|", "&") else 0
        elif char == "&":
            if following == ">":
                end_word()
            else:
                end_part()
                index += 1 if following == "&" else 0
        elif char in ";(){}`":
            end_part()
        else:
            word = (word or "") + char
        index += 1
    end_part()
    return parts


def _name(word: str) -> str:
    """`C:\\tools\\npm.cmd` is `npm`."""
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)


def _command(words: list[str]) -> tuple[str, str, list[str]]:
    """The program of a simple command, as written and by name, and its arguments."""
    index = 0
    while index < len(words):
        word, name = words[index], _name(words[index])
        if re.match(r"[A-Za-z_]\w*=", word):  # `CI=1 npm test`
            index += 1
        elif name in _WRAPPERS or name == "timeout":
            index += 1
            while index < len(words) and (
                words[index].startswith("-")
                or (name == "env" and "=" in words[index])
                or (name == "timeout" and words[index][:1].isdigit())
            ):
                index += 1
        else:
            return word, name, words[index + 1 :]
    return "", "", []


def _inner(name: str, args: list[str]) -> str:
    """The command line that `bash -c` or `cmd /c` runs."""
    flags = {
        "bash": ("-c", "-lc"),
        "sh": ("-c",),
        "zsh": ("-c", "-lc"),
        "dash": ("-c",),
        "cmd": ("/c", "//c", "/k"),
        "powershell": ("-c", "-command"),
        "pwsh": ("-c", "-command"),
    }.get(name, ())
    for position, arg in enumerate(args):
        if arg.lower() in flags:
            rest = args[position + 1 :]
            return rest[0] if len(rest) == 1 else " ".join(rest)
    if name == "find":
        for position, arg in enumerate(args):
            if arg in ("-exec", "-execdir"):
                return " ".join(args[position + 1 :])
    return ""


# --- the rules at work ---


def _as_path(text: str) -> str:
    """A path of Git Bash or WSL as Windows writes it, when that drive is there."""
    mount = _MOUNT.match(text)
    if mount and Path(f"{mount[1]}:/").exists():
        return f"{mount[1]}:/{mount[2]}"
    return text


def _outside(word: str, root: Path, here: Path, writes: bool) -> bool:
    """Does the word name a file or folder outside the clone?"""
    if word.startswith("-"):
        if "=" not in word:
            return False
        word = word.split("=", 1)[1]
    if _HOME.search(word):
        return True
    text = word.replace("\\", "/")
    if "://" in text or text.lower() in _NOWHERE:
        return False  # an address is judged by the rules of the network
    if text.startswith("//"):
        return bool(re.match(r"//[\w.-]+/[\w$.-]+", text))  # \\server\share
    text = _as_path(text)
    if re.match(r"[A-Za-z]:/", text):
        target = Path(text)
    elif text.startswith("/"):
        if any(text == folder or text.startswith(f"{folder}/") for folder in _SYSTEM_ROOTS):
            return True
        if text == "/":
            return writes
        target = Path(text)
        # `/api/tasks` in a search is no path: only what is there, or is written next to what is
        there = target.exists() or (writes and target.parent.exists())
        if not (len(target.parts) > 2 and there):
            return False
    elif ".." in text.split("/"):
        target = here / text
    else:
        return False
    return not target.resolve().is_relative_to(root)


def _in_git(word: str, writes: bool) -> bool:
    """Does the word reach into the .git folder? Leaving it out of a search is fine."""
    if re.match(r"--(exclude|exclude-dir|ignore|glob)=", word):
        return False
    parts = word.split("=", 1)[-1].replace("\\", "/").split("/")
    if ".git" not in parts:
        return False
    after = [p for p in parts[parts.index(".git") + 1 :] if p not in ("", "*", "**")]
    return bool(after) or writes


def _git(args: list[str]) -> str:
    rest = list(args)
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        if option in ("--version", "--help"):
            return ""
        if option not in _GIT_HARMLESS:
            return f"`git {option}` is not allowed: run git on this repository as it is."
    if not rest:
        return ""
    verb, more = rest[0], rest[1:]
    if verb not in _GIT_READS:
        return (
            f"`git {verb}` is not allowed: git only reads here (status, diff, log, show, blame, "
            "grep, ls-files). The program commits for you. Move or delete files with plain "
            "commands."
        )
    if verb == "branch":
        named = any(not a.startswith("-") for a in more)
        listing = any(a in _GIT_BRANCH_LISTS for a in more)
        if any(_GIT_BRANCH_CHANGES.match(a) for a in more) or (named and not listing):
            return "`git branch` may only list branches here."
    return ""


def _local(address: str) -> bool:
    try:
        host = urlsplit(address if "://" in address else f"http://{address}").hostname or ""
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".localhost")


def _port(address: str) -> int | None:
    """The port that a request goes to. None when it is not written as a number."""
    split = urlsplit(address if "://" in address else f"http://{address}")
    try:
        return split.port or (443 if split.scheme == "https" else 80)
    except ValueError:
        return None


def _addresses(name: str, args: list[str]) -> list[str] | None:
    """What a web request asks for. None when an option can send it somewhere else."""
    found, index = [], 0
    values = _CURL_VALUES if name == "curl" else _WGET_VALUES
    elsewhere = _CURL_ELSEWHERE if name == "curl" else _WGET_ELSEWHERE
    powershell = name not in ("curl", "wget")
    while index < len(args):
        arg = args[index]
        index += 1
        if not arg.startswith("-") or arg == "-":
            found += [] if arg == "-" else [arg]
            continue
        if powershell:
            option = arg.lower().split(":")[0]
            if option in ("-proxy", "-infile"):
                return None
            if option == "-uri":
                found += args[index : index + 1]
            index += 0 if option in _PS_SWITCHES else 1
            continue
        # `-sSfo file`: the last letter of a bundle takes the value
        last = f"-{arg[-1]}" if re.fullmatch(r"-[A-Za-z]{2,}", arg) else arg
        if arg in elsewhere or last in elsewhere:
            return None
        if arg.startswith("--url="):
            found.append(arg[6:])
        elif arg == "--url":
            found += args[index : index + 1]
            index += 1
        elif arg in values or last in values:
            index += 1
    return found


def _network(name: str, args: list[str], taken: frozenset[int]) -> str:
    only_here = (
        "Only this computer can be asked (localhost), with the address written out. Read the web "
        "with WebSearch and WebFetch."
    )
    if name in _REMOTE_TOOLS:
        return f"`{name}` is not allowed. {only_here}"
    web = ("curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "http", "https")
    if name not in web:
        return ""
    asked = _addresses(name, args)
    if asked is None or not all(map(_local, asked)):
        return f"This request leaves the computer. {only_here}"
    ports = {_port(address) for address in asked} if taken else set()
    if None in ports:
        return "Write the port as a number, so that your server can be told from other programs."
    if used := sorted(ports & taken):
        return (
            f"Port {used[0]} belongs to a program that ran here before you started, so it is not "
            f"yours to ask, and your server cannot have got it. Start it on a free port, such as "
            f"{free_port()}, and read what it prints."
        )
    return ""


def _installed(target: str, root: Path, here: Path) -> bool:
    if "@" in target[1:]:  # a version: npx would fetch it
        return False
    folders = [root, here, *(p for p in root.iterdir() if p.is_dir())]
    folders += [p for p in here.parents if p.is_relative_to(root)]
    return any(
        (folder / "node_modules" / ".bin" / target).exists()
        or (folder / "node_modules" / target).is_dir()
        for folder in folders
    )


def _npx(args: list[str], root: Path, here: Path) -> str:
    if "--no-install" in args or "--no" in args:
        return ""
    if any(a in ("-y", "--yes", "-p", "--package") or a.startswith("--package=") for a in args):
        return f"This {_NO_PACKAGE}"
    target = next((a for a in args if not a.startswith("-")), "")
    if target and not _installed(target, root, here):
        return f"`npx {target}` {_NO_PACKAGE}"
    return ""


def _packages(program: str, name: str, args: list[str], root: Path, here: Path) -> str:
    verbs = [a for a in args if not a.startswith("-")]
    if name in ("uvx", "bunx", "pipx"):
        return f"`{name}` {_NO_PACKAGE}"
    if name == "uv":
        if verbs[:1] == ["tool"]:
            return f"`uv tool` {_NO_PACKAGE}"
        if verbs[:2] == ["pip", "install"]:
            return "Add libraries with `uv add`, so that the project names them."
        if verbs[:1] == ["run"]:
            for arg in args[args.index("run") + 1 :]:
                if not arg.startswith("-"):
                    break  # from here on the arguments are those of the command
                if arg == "--with" or arg.startswith("--with"):
                    return f"`uv run --with` {_NO_PACKAGE}"
    if name in ("npm", "pnpm", "yarn", "bun"):
        if "-g" in args or "--global" in args or verbs[:1] == ["global"]:
            return _NOT_GLOBAL
        if verbs[:1] == ["dlx"]:
            return f"`{name} dlx` {_NO_PACKAGE}"
        if verbs[:1] in (["exec"], ["x"]):
            return _npx(args[args.index(verbs[0]) + 1 :], root, here)
    if name == "npx":
        return _npx(args, root, here)
    python = re.fullmatch(r"python[\d.]*|py", name)
    if (name in ("pip", "pip3") or (python and args[:2] == ["-m", "pip"])) and "install" in args:
        own = ("/" in program or "\\" in program) and not _outside(program, root, here, False)
        if not own:  # the pip of the project's own environment is fine
            return f"{_NOT_GLOBAL} Use the package manager of the project."
    if name in _INSTALLERS and any(v in ("install", "add", "uninstall", "remove") for v in verbs):
        return _NOT_GLOBAL
    if name == "dotnet" and verbs[:2] == ["tool", "install"]:
        return _NOT_GLOBAL
    return ""


def _kills_by_name(name: str, args: list[str]) -> bool:
    lower = [a.lower() for a in args]
    if name in ("pkill", "killall"):
        return True
    if name == "taskkill":
        return any(a.lstrip("/-") == "im" for a in lower)
    if name in ("stop-process", "spps"):
        return not ("-id" in lower or (args and args[0].isdigit()))
    if name == "kill":
        return "-name" in lower or "-processname" in lower or "-1" in args[1:]
    return name == "wmic" and ("delete" in lower or "terminate" in lower)


def _changes_system(name: str, args: list[str]) -> bool:
    lower = [a.lower() for a in args]
    if name in _SYSTEM_TOOLS:
        return True
    if name == "reg":
        return lower[:1] != [] and lower[0] in (
            "add",
            "delete",
            "import",
            "restore",
            "load",
            "copy",
        )
    if name == "sc":  # the service tool; in PowerShell `sc` also writes a file
        return lower[:1] != [] and lower[0] in ("create", "delete", "config", "stop", "start")
    if name == "start-process" and "runas" in lower:
        return True
    return any(re.match(r"hk(lm|cu|cr|u):", a) for a in lower)


def _problem(part: _Part, root: Path, here: Path, taken: frozenset[int]) -> str:
    program, name, args = _command(part.words)
    lower = [a.lower() for a in args]
    if name == "git" and (reason := _git(args)):
        return reason
    if reason := _network(name, args, taken) or _packages(program, name, args, root, here):
        return reason
    if _kills_by_name(name, args):
        return "Stop processes by their number only: by name you would stop programs of the user."
    if _changes_system(name, args):
        return "The settings of the computer are not yours to change."
    if name in ("invoke-expression", "iex", "eval"):
        return "This hides what runs: write the command out."
    if name in ("powershell", "pwsh") and any(
        re.fullmatch(r"-(e|ec|enc|encodedcommand)", a) for a in lower
    ):
        return "An encoded command cannot be checked: write it out."
    if part.piped and name in _SHELLS and all(a.startswith("-") for a in args):
        return "A script that comes through a pipe cannot be checked: run a file or a command."
    writes = name in _WRITERS
    if any(_in_git(w, writes) for w in args) or any(_in_git(w, True) for w in part.redirects):
        return "The .git folder is not yours to touch."
    if name in _MOVES and not [a for a in args if not a.startswith("-")]:
        return "Say where to go: a bare `cd` leaves the repository."
    walks = name in _WALKERS
    if any(_outside(w, root, here, writes or walks) for w in args) or any(
        _outside(w, root, here, True) for w in part.redirects
    ):
        return (
            "This reaches outside the folder of the repository. Keep to it; for files of your own "
            f"use {SCRATCH}"
        )
    return ""


def _moved(part: _Part, here: Path) -> Path:
    """Where the next command of the line runs."""
    _, name, args = _command(part.words)
    target = next((a for a in args if not a.startswith("-")), "")
    if name not in _MOVES or not target:
        return here
    return (here / _as_path(target.replace("\\", "/"))).resolve()


def command_problem(
    command: str,
    root: Path,
    here: Path | None = None,
    powershell: bool = False,
    taken: frozenset[int] = frozenset(),
) -> str:
    """Why a command line may not run in the clone `root`, or an empty string.

    `here` is the folder the shell is in, `taken` the ports that other programs listen on.
    """
    root = root.resolve()
    here = (here or root).resolve()
    if re.search(r"SetEnvironmentVariable\s*\([^)]*\b(User|Machine)\b", command, re.IGNORECASE):
        return "The settings of the computer are not yours to change."
    for part in _parse(command, powershell):
        if reason := _problem(part, root, here, taken):
            return reason
        _, name, args = _command(part.words)
        inner = _inner(name, args)
        shell = powershell if name == "find" else name in ("powershell", "pwsh")
        if inner and (reason := command_problem(inner, root, here, shell, taken)):
            return reason
        here = _moved(part, here)
    return ""


def file_problem(
    path: str, root: Path, writable: Callable[[str], bool], planning: bool = False
) -> str:
    """Why a file may not be written, or an empty string."""
    root = root.resolve()
    target = Path(_as_path(path.replace("\\", "/")))
    target = (target if target.is_absolute() else root / target).resolve()
    if not target.is_relative_to(root):
        return "Keep to the folder of the repository."
    relative = target.relative_to(root).as_posix()
    if ".git" in relative.split("/"):
        return "The .git folder is not yours to touch."
    if relative.startswith(SCRATCH):
        return ""
    if planning:
        return "Nothing is written while you plan: return the plan first."
    if not writable(relative):
        return (
            f"You may not change {relative}: the program or another role writes it, or it is how "
            "the checks are run."
        )
    return ""


class Guard:
    """The hooks of one agent call, and what they saw."""

    def __init__(
        self,
        root: Path,
        writable: Callable[[str], bool],
        planning: bool = False,
        record: bool = False,
        taken: frozenset[int] = frozenset(),
    ) -> None:
        self.root = root.resolve()
        self.writable, self.planning, self.record = writable, planning, record
        self.taken = taken  # the ports that other programs listened on before the call
        self.refused: list[str] = []
        self.seen: list[tuple[str, str]] = []  # tool, then the command or the file
        self.outputs: list[tuple[str, str]] = []  # what tools answered, when `record`

    def hooks(self) -> dict[str, list[Any]]:
        from claude_agent_sdk import HookMatcher

        before = [
            HookMatcher("Bash|PowerShell", [self.before_command], on_failure="block"),
            HookMatcher("Write|Edit", [self.before_write], on_failure="block"),
        ]
        if not self.record:
            return {"PreToolUse": before}
        return {
            "PreToolUse": [*before, HookMatcher("Read", [self.before_read])],
            "PostToolUse": [HookMatcher("Read|Bash|PowerShell", [self.after_use])],
        }

    def _answer(self, reason: str, what: str) -> dict[str, Any]:
        if not reason:
            return {}
        what = " ".join(what.split())
        self.refused.append(f"`{what[:160]}`: {reason}")
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }

    async def before_command(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        command = str(data["tool_input"].get("command", ""))
        tool = str(data.get("tool_name", "Bash"))
        self.seen.append((tool, command))
        here = Path(data.get("cwd") or self.root).resolve()
        here = here if here.is_relative_to(self.root) else self.root
        reason = command_problem(command, self.root, here, tool == "PowerShell", self.taken)
        return self._answer(reason, command)

    async def before_write(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        path = str(data["tool_input"].get("file_path", ""))
        self.seen.append((str(data.get("tool_name", "Write")), path))
        return self._answer(file_problem(path, self.root, self.writable, self.planning), path)

    async def before_read(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        self.seen.append(("Read", str(data["tool_input"].get("file_path", ""))))
        return {}

    async def after_use(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        self.outputs.append((str(data.get("tool_name", "")), str(data.get("tool_response", ""))))
        return {}
