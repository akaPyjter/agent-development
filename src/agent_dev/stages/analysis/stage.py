from agent_dev.core.flow import Outcome
from agent_dev.core.models import GateResult
from agent_dev.stages.analysis.contract import Analysis
from agent_dev.stages.base import Stage, StageContext, check_read_only, feature_brief


class AnalysisStage(Stage):
    key = "analysis"
    role = "analyst"
    output_model = Analysis
    gate_id = "B1"
    document = "01-analysis.md"

    def task(self, ctx: StageContext) -> str:
        parts = [feature_brief(ctx.run)]
        if ctx.run.iterations.get(self.key):
            parts.append(f"Your previous analysis is in `{ctx.run.spec_dir}/{self.document}`.")
        return "\n\n".join(parts)

    def gate(self, ctx: StageContext, output: Analysis, gate: GateResult) -> None:
        go = output.verdict == "go"
        major = [o.text for o in output.objections if o.severity == "major"]
        unanswered = [q.text for q in output.questions if not q.answer.strip()]
        gate.add("no major objection with 'go'", not (go and major), "; ".join(major) if go else "")
        gate.add(
            "no open question with 'go'",
            not (go and unanswered),
            "; ".join(unanswered) if go else "",
        )
        match output.verdict:
            case "needs_clarification":
                gate.add("says what is unclear", bool(output.questions or output.objections))
            case "reject":
                gate.add("says why", bool(output.objections))
            case "too_big":
                gate.add("proposes a split", len(output.split_proposal) >= 2)
        check_read_only(ctx, gate, self.document)

    def outcome(self, ctx: StageContext, output: Analysis, gate: GateResult) -> Outcome:
        if output.verdict == "go":
            return Outcome("go")
        lines = [f"Verdict: {output.verdict}. {output.summary}"]
        lines += [f"Objection ({o.severity}): {o.text}" for o in output.objections]
        lines += [f"Question: {q.text}" for q in output.questions if not q.answer]
        if output.simpler_alternative:
            lines.append(f"Simpler alternative: {output.simpler_alternative}")
        lines += [f"Proposed part {i}: {part}" for i, part in enumerate(output.split_proposal, 1)]
        return Outcome("needs_input", "\n".join(lines))
