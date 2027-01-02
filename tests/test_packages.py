"""The check of a new library. A stand-in answers for deps.dev: no test uses the network."""

from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError

import pytest

from agent_dev.core.errors import EnvironmentFailure
from agent_dev.target import packages

OLD = (datetime.now(UTC) - timedelta(days=400)).isoformat()
FRESH = (datetime.now(UTC) - timedelta(days=2)).isoformat()


def database(monkeypatch, answer):
    asked = []
    monkeypatch.setattr(packages, "fetch", lambda url: asked.append(url) or answer)
    return asked


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ({"publishedAt": OLD}, ""),
        (None, "there is no such package"),
        ({"publishedAt": OLD, "isDeprecated": True, "deprecatedReason": "use y"}, "use y"),
        ({"publishedAt": OLD, "projectStatus": {"status": "quarantined"}}, "quarantined"),
        ({"publishedAt": OLD, "advisoryKeys": [{"id": "GHSA-1"}]}, "known holes: GHSA-1"),
        ({"publishedAt": FRESH}, "only 2 days old"),
    ],
)
def test_what_speaks_against_a_library(monkeypatch, answer, problem):
    database(monkeypatch, answer)
    found = packages.problem("npm", "some-package", "1.2.3")
    assert (problem in found) if problem else found == ""


def test_only_the_name_and_the_version_are_sent(monkeypatch):
    asked = database(monkeypatch, {"publishedAt": OLD})
    packages.problem("pypi", "Typing_Extensions", "4.1")
    packages.problem("npm", "@scope/name", "1/../..")
    assert asked == [
        f"{packages.API}/pypi/packages/typing-extensions/versions/4.1",
        f"{packages.API}/npm/packages/%40scope%2Fname/versions/1%2F..%2F..",
    ]


@pytest.mark.parametrize(
    "error", [URLError("no network"), HTTPError("u", 500, "broken", None, None)]
)
def test_without_an_answer_the_run_stops(monkeypatch, error):
    def refuse(*args, **kwargs):
        raise error

    monkeypatch.setattr(packages.urllib.request, "urlopen", refuse)
    with pytest.raises(EnvironmentFailure, match="cannot be checked"):
        packages.fetch("https://api.deps.dev/x")


def test_an_unknown_package_is_no_error(monkeypatch):
    def missing(*args, **kwargs):
        raise HTTPError("u", 404, "not found", None, None)

    monkeypatch.setattr(packages.urllib.request, "urlopen", missing)
    assert packages.fetch("https://api.deps.dev/x") is None
