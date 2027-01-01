"""The web pages that an agent came across in one call, told by hooks of the Claude Agent SDK.

They are the proof for a source, and the only pages that WebFetch may open: an address the agent
puts together itself could carry your code away in it, and a page on the web could ask it to. For
the same reason a link inside a page does not count: the model that reads a page for the agent
writes down whatever address it is asked for. Neither does an address in the agent's task. The task
repeats what agents wrote, so a source that the gate turned down would come back as a known page.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator
from typing import Any

from agent_dev.target.evidence import address

REFUSED = (
    "Only a page that a search returned, or that the user named, can be opened. Search for the "
    "page first."
)
# what WebFetch says about an address that sends it to another host
_REDIRECT = re.compile(r"Redirect URL[^\n]*?\s(https?://\S+)")


class Pages:
    def __init__(self, known: Collection[str] = ()) -> None:
        """`known`: the pages that may be opened from the start, as `address` writes them."""
        self.seen = set(known)

    def hooks(self) -> dict[str, list[Any]]:
        from claude_agent_sdk import HookMatcher

        return {
            "PreToolUse": [HookMatcher("WebFetch", [self.before_fetch], on_failure="block")],
            "PostToolUse": [HookMatcher("WebSearch|WebFetch", [self.after_use])],
        }

    async def before_fetch(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        if address(str(data["tool_input"].get("url", ""))) in self.seen:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": REFUSED,
            }
        }

    async def after_use(self, data: Any, tool_use_id: str | None, context: Any) -> Any:
        response = data.get("tool_response")
        if not isinstance(response, dict):
            return {}
        if data.get("tool_name") == "WebSearch":
            # the addresses it found, not the words around them: those repeat the query
            found = set(_addresses_in(response.get("results")))
        else:
            moved = 300 <= response.get("code", 0) < 400
            match = _REDIRECT.search(str(response.get("result", ""))) if moved else None
            found = {address(match[1])} if match else set()
        self.seen |= found - {""}
        return {}


def _addresses_in(value: object) -> Iterator[str]:
    """Every `url` of a structured result."""
    if isinstance(value, dict):
        if isinstance(url := value.get("url"), str):
            yield address(url)
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _addresses_in(item)
