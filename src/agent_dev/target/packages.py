"""Is a library that an agent wants to add real, kept up and free of known holes?

Asks deps.dev, the public package database of Google. Only the name and the version of the package
leave your computer. Models invent package names, and attackers register what models invent: so
this is code, not a question to an agent.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from agent_dev.core.errors import EnvironmentFailure

API = "https://api.deps.dev/v3/systems"
MIN_AGE = timedelta(days=7)  # a version that was just taken over is usually found within days
TIMEOUT_SECONDS = 20


def fetch(url: str) -> dict[str, Any] | None:
    """What the database says, or None when it knows no such thing."""
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise _unreachable(error) from error
    except (OSError, ValueError) as error:
        raise _unreachable(error) from error


def _unreachable(error: Exception) -> EnvironmentFailure:
    return EnvironmentFailure(
        f"deps.dev could not be asked, so a new library of the design cannot be checked: {error}"
    )


def problem(ecosystem: str, name: str, version: str) -> str:
    """Why this version should not be used, or an empty string."""
    if ecosystem == "pypi":  # PyPI does not tell these names apart
        name = re.sub(r"[-_.]+", "-", name).lower()
    package = quote(name.strip(), safe="")
    url = f"{API}/{ecosystem}/packages/{package}/versions/{quote(version.strip(), safe='')}"
    if (found := fetch(url)) is None:
        return "there is no such package or version"
    if found.get("isDeprecated"):
        return f"it is deprecated: {found.get('deprecatedReason') or 'no reason given'}"
    status = (found.get("projectStatus") or {}).get("status", "active")
    if status != "active":
        return f"its project is {status}"
    if holes := [key.get("id", "?") for key in found.get("advisoryKeys") or []]:
        return f"it has known holes: {', '.join(holes[:5])}"
    if published := found.get("publishedAt"):
        age = datetime.now(UTC) - datetime.fromisoformat(published)
        if age < MIN_AGE:
            return f"it is only {age.days} days old: take one that has been out for a week"
    return ""
