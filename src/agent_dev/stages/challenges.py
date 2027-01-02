"""A challenger, usually the Analyst, questions a role's result, and the author has to answer.

The author either changes its work or shows why it is right. Code checks that every challenge got
an answer, that an accepted one changed something and that a rejection quotes its proof.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field, create_model

from agent_dev.core.models import Challenge, ChallengeAnswer, Challenges, GateResult
from agent_dev.target.evidence import is_quoted

SHARED = Path(__file__).parent / "_shared"


class ChallengeList(BaseModel):
    """What the challenger returns."""

    summary: str = Field(description="What you make of the result as a whole, in a few sentences.")
    challenges: list[Challenge] = Field(
        [], max_length=4, description="The weightiest first. None is a good result."
    )


def reply_model(output_model: type[BaseModel]) -> type[BaseModel]:
    """What an author returns: its answers, and its result in the stage's own form."""
    return create_model(
        f"{output_model.__name__}Reply",
        answers=(list[ChallengeAnswer], Field(description="One for every challenge.")),
        result=(
            output_model | None,
            Field(
                None,
                description="Your complete result, when a part of it changed. Leave it out when "
                "it stays as it was.",
            ),
        ),
    )


def prompt(stage_folder: Path) -> str:
    """How to challenge in general, then what to look for in this stage."""
    parts = (SHARED / "challenge.md", stage_folder / "challenge.md")
    return "\n".join(part.read_text(encoding="utf-8") for part in parts)


def numbered(root: Path, asked: ChallengeList) -> Challenges:
    """Number the challenges and drop those whose quote does not exist."""
    real = [c for c in asked.challenges if is_quoted(root, c.file, c.quote)]
    return Challenges(
        summary=asked.summary,
        asked={f"CH-{number}": challenge for number, challenge in enumerate(real, 1)},
        dropped=[f"{c.file}: {c.quote[:80]}" for c in asked.challenges if c not in real],
    )


def note_for_author(challenges: Challenges, who: str = "Analyst") -> str:
    lines = [(SHARED / "answer.md").read_text(encoding="utf-8").replace("{who}", who)]
    for number, challenge in challenges.asked.items():
        lines.append(
            f"**{number}** ({challenge.severity}), on `{challenge.file}`: "
            f'"{challenge.quote}"\n{challenge.challenge}\nIf you are wrong: '
            f"{challenge.consequence}"
            + (f"\nSuggestion: {challenge.suggestion}" if challenge.suggestion else "")
        )
    return "\n\n".join(lines)


def check_answers(root: Path, gate: GateResult, challenges: Challenges) -> None:
    given = Counter(answer.id for answer in challenges.answers)
    wrong = [f"{number}: no answer" for number in challenges.asked if number not in given]
    wrong += [f"{number}: no such challenge" for number in given if number not in challenges.asked]
    wrong += [f"{number}: more than one answer" for number, count in given.items() if count > 1]
    gate.add("every challenge has one answer", not wrong, ", ".join(wrong))

    accepted = [a.id for a in challenges.answers if a.decision == "accepted"]
    unchanged = accepted if not challenges.changed else []
    gate.add("accepted challenges changed the result", not unchanged, ", ".join(unchanged))

    unproven = [
        f"{a.id}: the quote is not in {a.file or 'a file'}"
        for a in challenges.answers
        if a.decision == "rejected" and not is_quoted(root, a.file, a.quote)
    ]
    gate.add("rejected challenges are answered with a quote", not unproven, ", ".join(unproven))


def disagreements(challenges: Challenges | None) -> list[str]:
    """What you may want to judge yourself: the author did not follow the challenger."""
    return [
        f"{number} ({challenge.severity}): {challenge.challenge} - The author disagrees: "
        f"{answer.text}"
        for number, challenge, answer in (challenges.rejected if challenges else [])
    ]
