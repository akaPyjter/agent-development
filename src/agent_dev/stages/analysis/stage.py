import re
from typing import Any

from pydantic import BaseModel

from agent_dev.config import default_settings
from agent_dev.core.flow import Outcome
from agent_dev.core.models import AnswerField, GateResult
from agent_dev.stages.analysis.contract import (
    Analysis,
    AnalysisPass,
    CheckReport,
    Draft,
    FinalAnalysis,
)
from agent_dev.stages.analysis.loop import (
    Limits,
    last_cycle,
    open_cycle,
    plan_next,
    standings,
    unruled,
)
from agent_dev.stages.base import (
    Assignment,
    Stage,
    StageContext,
    Turn,
    check_read_only,
    feature_brief,
)
from agent_dev.target import knowledge
from agent_dev.target.evidence import inside, is_quoted
from agent_dev.target.knowledge import KnowledgeChange

FORMS: dict[str, type[BaseModel]] = {"draft": Draft, "check": CheckReport, "final": FinalAnalysis}
PROMPTS = {"draft": "prompt.md", "check": "check.md", "final": "final.md"}

NOT_ASKED = (
    'The run is on full auto: the user was not asked. What the document marks with "(full auto)" '
    "was chosen by a program. Treat it as an assumption, never as a decision or as words of the "
    "user."
)

# Words that sound like a requirement and cannot be checked.
VAGUE = re.compile(
    r"\b(user[- ]friendly|intuitive(ly)?|seamless(ly)?|appropriate(ly)?|proper(ly)?|correctly|"
    r"as (needed|expected|usual)|if (needed|necessary|possible)|easy to use|and so on|quickly)\b"
    r"|\betc\b",
    re.IGNORECASE,
)


class AnalysisStage(Stage):
    """A loop: every turn of this stage is one pass, see `loop.py`."""

    key = "analysis"
    role = "analyst"
    output_model = AnalysisPass
    gate_id = "B1"
    document = "01-analysis.md"

    # --- the loop ---

    def _passes(self, ctx: StageContext) -> list[AnalysisPass]:
        numbers = range(1, ctx.run.iterations.get(self.key, 0) + 1)
        return [ctx.output(self.key, number, AnalysisPass) for number in numbers]

    def _limits(self, ctx: StageContext) -> Limits:
        strongest, checkers = ctx.settings.model("ANALYST"), ctx.settings.check_models
        minimum, maximum = ctx.settings.analyst_passes
        if ctx.run.scenario:  # the prepared answers fit one length of the loop, not any
            usual = default_settings()
            minimum, maximum = usual.analyst_passes
            more = [model for model in usual.check_models if model != strongest]
            checkers = tuple(dict.fromkeys([*checkers, *more]))
        return Limits(strongest, checkers, minimum, maximum)

    def assignment(self, ctx: StageContext) -> Assignment:
        passes = self._passes(ctx)
        plan = plan_next(passes, self._limits(ctx))
        return Assignment(
            prompt=self.prompt(PROMPTS[plan.kind]) + "\n" + self.prompt("standard.md"),
            output_model=FORMS[plan.kind],
            label=f"pass {len(open_cycle(passes)) + 1}, {plan.kind}",
            model=plan.model,
            effort=ctx.settings.effort("ANALYST_CHECK" if plan.kind == "check" else "ANALYST"),
        )

    def collect(self, ctx: StageContext, answer: BaseModel, model: str) -> AnalysisPass:
        passes = self._passes(ctx)
        plan = plan_next(passes, self._limits(ctx))
        kept = AnalysisPass(kind=plan.kind, model=model, why=plan.why, **{plan.kind: answer})
        if isinstance(answer, CheckReport):
            number = len(open_cycle(passes)) + 1
            real = [c for c in answer.corrections if is_quoted(ctx.clone, c.file, c.quote)]
            kept.corrections = {f"{number}.{i}": c for i, c in enumerate(real, 1)}
            kept.dropped = [
                f"{c.file}: {c.quote[:80]}" for c in answer.corrections if c not in real
            ]
        elif answer.story:
            for fact in answer.story.today:  # agents may give the full path of the clone
                fact.file = inside(ctx.clone, fact.file) or fact.file
        return kept

    # --- what the agent is told ---

    def task(self, ctx: StageContext) -> str:
        cycle = open_cycle(self._passes(ctx))
        kind = plan_next(self._passes(ctx), self._limits(ctx)).kind
        document = f"`{ctx.run.spec_dir}/{self.document}`"
        answers = "the recommended answers" if ctx.run.full_auto else "the answers of the user"
        parts = [feature_brief(ctx)]
        if kind == "draft":
            sent_back = [d for d in ctx.run.decisions if d.kind == "analysis"]
            if sent_back and sent_back[-1].auto:
                parts.append(
                    f"Your previous analysis is in {document}. Analyse the request again in the "
                    "light of the feedback."
                )
            elif ctx.run.iterations.get(self.key):
                parts.append(
                    f"The user sent your previous analysis back. It is in {document}, with "
                    "the user's comments. Analyse the request again in their light."
                )
            parts.append(knowledge.state(ctx.clone))
        elif kind == "check":
            parts.append(f"The analysis to check is {document}, with {answers}.")
            if cycle[-1].check and cycle[-1].check.another_check:
                parts.append(f"The check before you asks you to look at: {cycle[-1].check.focus}")
            if open_ones := unruled(cycle):
                numbers = ", ".join(s.id for s in open_ones)
                parts.append(f"Confirm or refute these major corrections of it: {numbers}.")
        else:
            parts.append(f"The draft, {answers} and the corrections are in {document}.")
            if numbers := ", ".join(s.id for s in standings(cycle)):
                parts.append(f"Decide each of these corrections: {numbers}.")
            parts.append(knowledge.state(ctx.clone))
        if ctx.run.full_auto and kind != "draft":
            parts.append(NOT_ASKED)
        return "\n\n".join(parts)

    # --- the gate ---

    def gate(self, ctx: StageContext, output: AnalysisPass, gate: GateResult) -> None:
        cycle = open_cycle(self._passes(ctx))
        if output.check:
            _check_the_check(gate, output.check, [s.id for s in unruled(cycle)])
        else:
            _check_verdict(gate, output.analysis)
            _check_story(ctx, gate, output.analysis)
        if output.draft:
            _check_questions(gate, output.draft)
        if output.final:
            _check_resolutions(gate, output.final, [s.id for s in standings(cycle)])
        if output.dropped:
            gate.notes.append(f"{len(output.dropped)} correction(s) removed: no such quote")
        check_read_only(ctx, gate, self.document)

    def outcome(self, ctx: StageContext, output: AnalysisPass, gate: GateResult) -> Outcome:
        if output.draft and output.draft.questions:
            fields = tuple(
                AnswerField(
                    id=question.id,
                    text=question.question,
                    why=question.why,
                    options=question.options,
                    default=question.recommended,
                )
                for question in output.draft.questions
            )
            detail = (
                f"With the recommended answers: {output.draft.summary}\n\n"
                "These are the only questions. Later passes decide what is still open."
            )
            return Outcome("questions", detail, fields)
        if not output.final:
            return Outcome("next_pass", plan_next(self._passes(ctx), self._limits(ctx)).why)
        final = output.final
        if final.verdict == "go":
            return Outcome("go")
        lines = [final.summary]
        lines += [f"Objection ({o.severity}): {o.text}" for o in final.objections]
        if final.simpler_alternative:
            lines.append(f"Simpler alternative: {final.simpler_alternative}")
        lines += [f"Part {number}: {part}" for number, part in enumerate(final.split, 1)]
        return Outcome(final.verdict, "\n".join(lines))

    def knowledge_changes(self, output: AnalysisPass) -> list[KnowledgeChange]:
        return output.final.knowledge if output.final else []

    # --- the document ---

    def template_values(self, ctx: StageContext, turns: list[Turn]) -> dict[str, Any]:
        passes = [turn.output for turn in turns]
        cycle = last_cycle(passes)
        latest = turns[len(turns) - len(cycle) :]
        replies = [d for turn in latest for d in turn.decisions if d.kind == "questions"]
        return {
            "analysis": next(one.analysis for one in reversed(cycle) if one.analysis),
            "finished": cycle[-1].kind == "final",
            "cycle": cycle,
            "questions": [q for one in cycle if one.draft for q in one.draft.questions],
            "answers": {key: text for reply in replies for key, text in reply.answers.items()},
            "comments": [reply.text for reply in replies if reply.text],
            "asked": not any(reply.auto for reply in replies),
            "standings": standings(cycle),
            "knowledge": turns[-1].knowledge,
        }


# --- checks of the gate ---


def _check_verdict(gate: GateResult, analysis: Analysis) -> None:
    major = [o.text for o in analysis.objections if o.severity == "major"]
    match analysis.verdict:
        case "go":
            gate.add("no major objection with 'go'", not major, "; ".join(major))
        case "reject":
            gate.add("says why", bool(analysis.objections))
        case "too_big":
            gate.add("proposes at least two parts", len(analysis.split) >= 2)


def _check_story(ctx: StageContext, gate: GateResult, analysis: Analysis) -> None:
    story = analysis.story
    if story is None:
        gate.add("describes the story", analysis.verdict == "reject")
        return
    ids = [rule.id for rule in story.rules]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    gate.add("every rule has its own number", not twice, ", ".join(twice))

    unproven = [
        fact.text
        for fact in story.today
        if not is_quoted(ctx.clone, fact.file, fact.quote)
        and (fact.quote or not fact.searched.strip())
    ]
    gate.add("facts about the application are quoted or searched", not unproven, _list(unproven))

    promises = [*(rule.text for rule in story.rules), *story.quality]
    promises += [example.then for rule in story.rules for example in rule.examples]
    promises += [edge.expected for edge in story.edge_cases]
    # what the application says word for word may be as vague as it likes
    own_words = {text: re.sub(r'"[^"]*"', "", text) for text in promises}
    vague = [f'"{m[0]}" in: {text}' for text, own in own_words.items() if (m := VAGUE.search(own))]
    gate.add("rules and results can be checked", not vague, _list(vague))


def _check_questions(gate: GateResult, draft: Draft) -> None:
    ids = [question.id for question in draft.questions]
    gate.add("every question has its own number", len(set(ids)) == len(ids), ", ".join(ids))
    wrong = [q.id for q in draft.questions if q.recommended not in q.options]
    gate.add("the recommended answer is one of the options", not wrong, ", ".join(wrong))


def _check_the_check(gate: GateResult, check: CheckReport, wanted: list[str]) -> None:
    ruled = [ruling.correction for ruling in check.rulings]
    missing = [number for number in wanted if number not in ruled]
    gate.add("rules on every major correction it was given", not missing, ", ".join(missing))
    named = bool(check.focus.strip()) or not check.another_check
    gate.add("says what another check should look at", named)


def _check_resolutions(gate: GateResult, final: FinalAnalysis, wanted: list[str]) -> None:
    decided = [resolution.correction for resolution in final.resolutions]
    missing = [number for number in wanted if number not in decided]
    gate.add("decides every correction", not missing, ", ".join(missing))


def _list(items: list[str]) -> str:
    return "\n" + "\n".join(f"- {item}" for item in items) if items else ""
