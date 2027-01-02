"""What the Architect returns.

The descriptions are part of the prompt: the agent reads them with the form it has to fill in. Code
checks what it can, see `stage.py`: an empty list is a good answer, an unproven line is not.
"""

from typing import Literal

from pydantic import BaseModel, Field

from agent_dev.stages.analysis.contract import Fact
from agent_dev.target.project_files import ArchitectureChange

Severity = Literal["high", "medium", "low"]


# --- what stands in the way, and what the design stands on ---


class Blocker(BaseModel):
    criterion: str = Field(description="The criterion that cannot be built as written: AC-n.")
    problem: str = Field(
        description="Why: what the code or a library does not allow, or what it would cost."
    )
    file: str = Field("", description="The file that shows it, relative to the repository.")
    quote: str = Field("", description="The passage that shows it, copied.")
    searched: str = Field(
        "",
        description="Only when the proof is that something does not exist, instead of file and "
        "quote: what you searched for, and where.",
    )
    instead: str = Field(description="The smallest change of the story that could be built.")


# --- how it is built ---


class DesignDecision(BaseModel):
    id: str = Field(description="AD-1, AD-2, ... in the order of reading.")
    decision: str = Field(description="What is chosen, in one or two sentences.")
    why: str
    rejected: list[str] = Field(
        min_length=1,
        description="The other ways that could have worked, one or two, each with why not in a "
        "sentence.",
    )
    hard_to_undo: bool = Field(
        False,
        description="True when stored data, an address or a format that others rely on makes it "
        "expensive to change later.",
    )


class Interface(BaseModel):
    name: str = Field(
        description="A function, route, form field, table, event or setting that another part "
        "calls or relies on. Not a helper that only one function uses."
    )
    signature: str = Field(
        description="Exactly as it is to be written: arguments and types, method and path, field "
        "names and formats."
    )
    on_bad_input: str = Field(description="What it does with input that does not fit.")
    file: str = Field(description="Where it lives.")
    replaces: str = Field(
        "", description="The line of today's code that it changes, copied. Empty when it is new."
    )


class FileChange(BaseModel):
    path: str
    change: str
    new: bool = Field(False, description="True for a file that does not exist yet.")


class PlanStep(BaseModel):
    text: str = Field(
        description="What to do, precise enough that two developers would build the same thing."
    )
    files: list[str] = Field(min_length=1, description="The paths of `files` that it touches.")
    criteria: list[str] = Field([], description="AC-n that it fulfils.")
    protections: list[str] = Field([], description="SEC-n that it puts in place.")


class Verification(BaseModel):
    criterion: str
    how: str = Field(description="How a test or a screenshot will show that it works.")


# --- security ---


class Entrance(BaseModel):
    name: str = Field(
        description="A place where something comes into the application: a route, a query or form "
        "field, a header, a file, a message, a stored value that someone else wrote."
    )
    written_by: str = Field(
        description="Who controls the value: anyone who can reach the address, a signed-in user, "
        "another system, only the operator."
    )
    protections: list[str] = Field([], description="SEC-n that cover it.")
    harmless_because: str = Field(
        "", description="Only without a protection: why nothing can go wrong here."
    )


class Protection(BaseModel):
    id: str = Field(description="SEC-1, SEC-2, ... in the order of reading.")
    attack: str = Field(
        description="Who does what, with which value, and what they get without the control."
    )
    control: str = Field(max_length=250, description="What stops it, exactly.")
    where: str = Field(description="The file and the function or line that enforces it.")
    test: str = Field(
        "",
        description="A check against the running application that fails without the control: "
        "what is sent, and what must be seen. Empty only when nothing outside can show it.",
    )
    untestable: str = Field(
        "",
        description="Without a test: why nothing outside can show it, and how a reader can check "
        "it in the code.",
    )
    asvs: str = Field(
        "", description="The requirement of OWASP ASVS 5.0 that it follows, such as 1.2.1."
    )


# --- when it grows and when it fails ---


class Growth(BaseModel):
    what: str = Field(
        description="What gets bigger with use: rows, users, requests, files, log lines."
    )
    cost: str = Field(
        description="What one action costs then: queries, calls, memory, bytes sent, per what."
    )
    limit: str = Field(
        description="How much this design holds, as a number, and what gives first then."
    )
    then: str = Field(
        description="The next step when that is near, and what lets it be taken without a rewrite."
    )


class Failure(BaseModel):
    case: str = Field(
        description="A step that stops half way, the same request twice, two people at once, a "
        "restart, a service that does not answer."
    )
    result: str = Field(description="What the user sees, and in which state the data is left.")


class StoredData(BaseModel):
    what: str = Field(description="The data whose form, place or meaning changes.")
    migration: str = Field(
        description="How what is stored today gets the new form, also when that stops half way "
        "or runs twice."
    )
    way_back: str = Field(description="How to return to the version before without losing data.")


class Library(BaseModel):
    ecosystem: Literal["pypi", "npm", "go", "cargo", "maven", "nuget", "rubygems", "other"]
    name: str
    version: str = Field(description="The exact version to use, one that you saw in the registry.")
    why: str = Field(description="What it does that is not worth writing and keeping here.")


class Service(BaseModel):
    name: str
    sent: str = Field(description="Which data leaves the application for it.")
    when_down: str = Field(
        description="The time limit of a call, and what the user sees when it fails or hangs."
    )


class NotBuilt(BaseModel):
    what: str = Field(
        description="A mechanism that a reader might expect: a cache, a queue, paging, a second "
        "instance."
    )
    sign: str = Field(description="What would show that it is time for it.")


# --- what stays open ---


class Risk(BaseModel):
    severity: Severity = Field(
        description="high: real harm that this design does not prevent, and the user should "
        "decide about it."
    )
    text: str = Field(description="What can still go wrong, for whom, and what would avoid it.")


class Weakness(BaseModel):
    severity: Severity
    file: str
    quote: str = Field(description="The passage with the hole, copied.")
    harm: str = Field(
        max_length=250,
        description="What an attacker can do with it today, in one or two sentences: it becomes a "
        "line of the backlog.",
    )
    fixed_by: str = Field(
        "",
        description="The SEC-n that closes it, when the feature touches this place. Empty: it "
        "goes into the backlog.",
    )


class Source(BaseModel):
    url: str = Field(description="A page that a search returned, that you opened or were given.")
    takeaway: str = Field(description="What you took from it for this design, in one sentence.")


class TechDesign(BaseModel):
    verdict: Literal["ready", "story_needs_change"]
    summary: str = Field(
        description="The design, or why the story needs a change, in a few sentences for someone "
        "who reads nothing else."
    )
    blockers: list[Blocker] = Field(
        [], description="Only with story_needs_change: what stands in the way."
    )
    today: list[Fact] = Field(
        [], description="What the code does today that the design would be wrong without."
    )
    approach: str = Field(
        "",
        description="How it works, from the request to the stored data and back, following the "
        "patterns of the repository. A few paragraphs.",
    )
    decisions: list[DesignDecision] = Field(
        [], description="What two developers could do differently, and get incompatible results."
    )
    interfaces: list[Interface] = []
    files: list[FileChange] = []
    steps: list[PlanStep] = Field([], description="In the order to build them.")
    verification: list[Verification] = []
    entrances: list[Entrance] = Field(
        [], description="Every one that the feature opens or changes, or whose value it uses."
    )
    protections: list[Protection] = []
    growth: list[Growth] = []
    nothing_grows: str = Field(
        "", description="Only when `growth` is empty: why use makes nothing bigger or slower."
    )
    failures: list[Failure] = Field(
        [], description="The cases that the design has to handle, or that would surprise."
    )
    stored_data: list[StoredData] = []
    libraries: list[Library] = Field([], description="New dependencies only.")
    services: list[Service] = Field([], description="New outside services that are called.")
    left_out: list[NotBuilt] = []
    risks: list[Risk] = Field(
        [], description="What this feature leaves open. A hole of today goes into `weaknesses`."
    )
    weaknesses: list[Weakness] = Field(
        [], description="Security holes that the application has today, met while reading."
    )
    architecture: list[ArchitectureChange] = Field(
        [],
        description="Changes to ARCHITECTURE.md, which says how the application is today. What "
        "this feature adds is written by the program once tests prove it. Often none.",
    )
    sources: list[Source] = Field(
        [], description="Every page of the web that changed something in this design."
    )
    standards: list[str] = Field(
        [],
        description="What CODE_STANDARDS.md lacks or has wrong for building this feature, one "
        "point each. The file is then brought up to date before the Developer starts. Often none.",
    )
    changes: list[str] = Field(
        [],
        description="Only when the design was sent back: what you changed, one thing each.",
    )
