"""Move a run forward: stage, gate, next step. Runs in a worker process, one per run."""

from __future__ import annotations

import os
import time
import traceback
from pathlib import Path

from agent_dev.agents.roles import ROLES
from agent_dev.agents.runner import AgentRequest, AgentResult
from agent_dev.agents.simulated import SimulatedRunner
from agent_dev.config import load_settings
from agent_dev.core.errors import CallLimitReached, EnvironmentFailure, PlanLimitReached
from agent_dev.core.flow import (
    STAGE_OF_STEP,
    Move,
    Outcome,
    after_decision,
    after_step,
    calls_limit_reached,
)
from agent_dev.core.models import (
    FINAL_STATUSES,
    CallRecord,
    Check,
    Decision,
    DecisionRecord,
    GateResult,
    Review,
    Run,
    Status,
    Step,
    now,
)
from agent_dev.core.preflight import BASELINE_CHECKS, run_preflight, slugify
from agent_dev.core.store import Store
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES
from agent_dev.stages.base import Stage, StageContext, check_findings
from agent_dev.target import history
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import (
    commit_all,
    fetch_branch,
    free_branch,
    head,
    remove_clone,
    reset_to,
)

# Questions asked after a step finished cleanly: the answer is added to that stage's document.
RECORDED_IN_DOCUMENT = ("analysis", "approval", "design_change", "rounds", "acceptance")


def open_store() -> Store:
    return Store(load_settings().workspace_dir)


def new_run(repo: str, feature: str, description: str, scenario: str | None) -> Run:
    settings = load_settings()
    store = Store(settings.workspace_dir)
    root = Path(repo)
    taken = [other.history_dir for other in store.list_runs() if Path(other.repo) == root]
    run = store.create(
        repo=repo,
        feature=feature,
        description=description,
        scenario=scenario,
        branch=f"feature/{slugify(feature)}",
        call_limit=settings.max_agent_calls,
        round_limit=settings.max_dev_qa_rounds,
    )
    run.history_dir = history.folder_name(root, run.created_at, slugify(feature), taken)
    store.save(run)
    store.remember_repo(root)
    store.event(run.id, "Run created")
    return run


def advance(run_id: int) -> None:
    """Work until the run needs you, ends, hits a limit or fails."""
    store = open_store()
    with store.lock(run_id, wait_seconds=20) as locked:
        if not locked:
            print(f"Another worker is busy with run {run_id}.")
            return
        (store.run_dir(run_id) / "worker.pid").write_text(str(os.getpid()), encoding="utf-8")
        pipeline = Pipeline(store, store.load(run_id))
        try:
            pipeline.advance()
        finally:  # whatever stopped it, your repository gets the history up to here
            pipeline.record()
    store.remove_saved()


def _stage_of(step: Step) -> str:
    others = {Step.APPROVAL: "story", Step.ACCEPTANCE: "delivery", Step.START: "start"}
    return others.get(step) or STAGE_OF_STEP.get(step, step.value)


class Pipeline:
    def __init__(self, store: Store, run: Run) -> None:
        self.store = store
        self.run = run

    def event(self, message: str) -> None:
        self.store.event(self.run.id, message)
        print(f"[run {self.run.id}] {message}", flush=True)

    @property
    def clone(self) -> Path:
        return self.store.clone_dir(self.run.id)

    def advance(self) -> None:
        if self.run.status in (Status.PAUSED, Status.FAILED):
            self.run.status, self.run.message, self.run.resume_at = Status.RUNNING, "", None
            self.store.save(self.run)
            self.event(f"Resumed at step {self.run.step}")
        elif self.run.status == Status.RUNNING and self.run.checkpoint:
            self.event("The last worker stopped in the middle of a step; repeating it")

        while self.run.status not in FINAL_STATUSES:
            if self.run.status == Status.WAITING:
                if (decision := self.store.next_decision(self.run)) is None:
                    return
                self.decide(decision)
                continue
            try:
                self.step()
            except CallLimitReached:
                self.apply(calls_limit_reached(self.run, load_settings().max_agent_calls))
            except PlanLimitReached as limit:
                self.run.status = Status.PAUSED
                self.run.resume_at = limit.resets_at.isoformat(timespec="seconds")
                self.run.message = str(limit)
                self.store.save(self.run)
                self.event(str(limit))
                return
            except EnvironmentFailure as error:
                self.fail(str(error))
                return
            except Exception as error:
                traceback.print_exc()
                self.fail(f"Unexpected error: {error!r}. Details are in worker.log.")
                return

    def fail(self, message: str) -> None:
        self.run.status, self.run.message = Status.FAILED, message
        self.store.save(self.run)
        self.event(f"Stopped by a problem: {message}")

    def record(self) -> None:
        """Write the history into your repository. Once the run has ended, commit it."""
        run = self.run
        if not run.history_dir or run.history_saved:
            return
        run.history_note = ""
        run.history_saved = run.status in FINAL_STATUSES
        try:
            history.write(run, self.store)
            if run.history_saved and (reason := history.commit(run)):
                run.history_note = (
                    f"The history is in {history.HISTORY_DIR}/{run.history_dir} but not "
                    f"committed: {reason}."
                )
                history.write(run, self.store)  # so that the reason is kept with it
        except Exception as error:  # the run itself must not suffer
            traceback.print_exc()
            run.history_saved = False
            run.history_note = f"The history could not be written to your repository: {error}"
            self.event(run.history_note)
        self.store.save(run)
        if run.history_saved and self.clone.is_dir():
            try:
                remove_clone(self.clone)
            except OSError:
                traceback.print_exc()  # removed later, with the rest of the run's folder

    # --- steps and decisions ---

    def step(self) -> None:
        self.event(f"Step {self.run.step}")
        if self.run.step == Step.START:
            outcome = run_preflight(self.run, self.store)
        elif self.run.step == Step.DONE:
            outcome = self.deliver()
        else:
            outcome = self.run_stage(STAGES[STAGE_OF_STEP[self.run.step]])
        self.event(f"Step {self.run.step}: {outcome.result}")
        self.apply(after_step(self.run, outcome))

    def decide(self, decision: Decision) -> None:
        run, question = self.run, self.run.question
        stage_key = _stage_of(run.step)
        label = next(o.label for o in question.options if o.action == decision.action)
        run.decisions.append(
            DecisionRecord(
                stage=stage_key,
                iteration=run.iterations.get(stage_key, 0) or 1,
                kind=question.kind,
                action=decision.action,
                label=label,
                text=decision.text,
            )
        )
        self.event(f"You chose: {label}")
        settings = load_settings()
        move = after_decision(
            run,
            decision.action,
            decision.text,
            settings.max_dev_qa_rounds,
            settings.max_agent_calls,
        )
        self.apply(move)
        if question.kind in RECORDED_IN_DOCUMENT and decision.action not in ("abandon", "accept"):
            ctx = StageContext(run, self.store, load_profile(self.clone))
            STAGES[stage_key].write(ctx, run.iterations[stage_key])
            commit_all(self.clone, f"agent-dev: your decision on {stage_key} (run {run.id})")

    def apply(self, move: Move) -> None:
        run = self.run
        run.step, run.status, run.message = move.step, move.status, move.message
        if move.question:
            run.questions_asked += 1
            move.question.id = f"q{run.questions_asked}"
        run.question = move.question
        if move.new_round:
            run.round += 1
            run.bugs_accepted = False  # the new round is judged afresh
        run.bugs_accepted = run.bugs_accepted or move.accept_bugs
        run.round_limit = max(run.round_limit + move.extra_rounds, run.round)
        run.call_limit += move.extra_calls
        run.feedback.update(move.feedback)
        run.dirty_ok = run.dirty_ok or move.dirty_ok
        if move.skip_failing and (gate := run.latest_gate("start")):
            failing = [c.name for c in gate.failures if c.name in BASELINE_CHECKS]
            run.skipped_checks = sorted({*run.skipped_checks, *failing})
        if move.approve_story:
            run.approved_story, run.approved_at = run.iterations["story"], now()
        if move.accept:
            run.accepted_at = now()
        self.store.save(run)
        if run.status == Status.WAITING:
            self.event(f"Waiting for you: {run.question.title}")

    # --- agent stages ---

    def run_stage(self, stage: Stage) -> Outcome:
        run = self.run
        if stage.role and not run.scenario and not ROLES[stage.role].real:
            return Outcome(
                "not_available",
                f"The {ROLES[stage.role].title} is not connected to Claude yet (docs/plan.md). "
                "The start checks passed. Pick a simulation scenario to see the whole pipeline.",
            )
        if run.checkpoint:  # the step is repeated: drop what the earlier attempt left behind
            reset_to(self.clone, run.checkpoint)
        run.checkpoint = head(self.clone)
        self.store.save(run)

        ctx = StageContext(run, self.store, load_profile(self.clone))
        iteration = run.iterations.get(stage.key, 0) + 1
        fixes = load_settings().max_gate_fixes
        attempt, session, rejected = 1, None, ""
        while True:
            output = None
            if stage.role:
                with stage.environment(ctx) as extra:
                    feedback = run.feedback.get(stage.key, "")
                    note = f"# Feedback for this turn\n\n{feedback}" if feedback else ""
                    task = "\n\n".join(filter(None, [stage.task(ctx), extra, note, rejected]))
                    result = self.call(
                        stage.role,
                        stage,
                        iteration,
                        attempt,
                        stage.prompt(),
                        task,
                        stage.output_model,
                        feedback=feedback,
                        resume=session,
                    )
                output, session = result.output, result.session_id
                self.store.save_output(run.id, stage.key, iteration, output)

            gate = GateResult(
                gate=stage.gate_id, stage=stage.key, iteration=iteration, attempt=attempt
            )
            stage.gate(ctx, output, gate)
            run.gates.append(gate)
            if gate.passed and stage.reviewer and (output is None or stage.wants_review(output)):
                self.review(ctx, stage, iteration, gate)
            self.store.save(run)
            for check in gate.failures:
                self.event(f"Gate {gate.gate} failed: {check.name}")
            if gate.passed or not stage.role or attempt > fixes:
                break
            attempt += 1
            failures = "\n".join(f"- {c.name}: {c.detail}" for c in gate.failures)
            rejected = f"# Your previous answer did not pass the gate\n\n{failures}"

        stage.write(ctx, iteration)
        if not gate.passed and stage.role:
            detail = "\n".join(f"{c.name}: {c.detail}" for c in gate.failures)
            return Outcome("gate_failed", detail)  # the checkpoint stays, for a retry
        run.iterations[stage.key] = iteration
        run.feedback.pop(stage.key, None)
        if commit_all(self.clone, f"agent-dev: {stage.key} (run {run.id}, turn {iteration})"):
            self.event(f"Committed the result of {stage.key}")
        run.checkpoint = None
        return stage.outcome(ctx, output, gate)

    def review(self, ctx: StageContext, stage: Stage, iteration: int, gate: GateResult) -> None:
        role = ROLES[stage.reviewer]
        mode = load_settings().review_mode(role.job)
        if mode == "off" or not (self.run.scenario or role.real):
            reason = "off in Settings" if mode == "off" else "not connected to Claude yet"
            gate.checks.append(Check(name="reviewer", status="skipped", detail=reason))
            return
        stage.write(ctx, iteration)  # the reviewer reads the current document
        result = self.call(
            role.key,
            stage,
            iteration,
            gate.attempt,
            stage.prompt("review.md"),
            stage.review_task(ctx),
            Review,
        )
        review = check_findings(ctx.clone, result.output)
        self.store.save_output(self.run.id, f"review-{stage.key}", iteration, review)
        high = [f.comment for f in review.findings if f.severity == "high"]
        detail = f"{len(review.findings)} finding(s), {len(review.dropped)} removed"
        if mode == "blocking" and high:
            gate.checks.append(
                Check(name="reviewer (blocking)", status="fail", detail="; ".join(high))
            )
        else:
            gate.checks.append(Check(name=f"reviewer ({mode})", status="pass", detail=detail))

    def call(
        self,
        role_key: str,
        stage: Stage,
        iteration: int,
        attempt: int,
        system_prompt: str,
        task: str,
        output_model: type,
        feedback: str = "",
        resume: str | None = None,
    ) -> AgentResult:
        run = self.run
        if run.agent_calls >= run.call_limit:
            raise CallLimitReached
        settings = load_settings()  # read again: you may have changed a model in the panel
        role = ROLES[role_key]
        request = AgentRequest(
            role=role,
            stage=stage.key,
            iteration=iteration,
            attempt=attempt,
            system_prompt=system_prompt,
            task=task,
            output_model=output_model,
            cwd=self.clone,
            spec_dir=run.spec_dir,
            model=settings.model(role.job),
            effort=settings.effort(role.job),
            timeout_seconds=settings.agent_timeout_seconds,
            feedback=feedback,
            resume=resume,
        )
        reference = load_profile(self.clone).reference_feature
        runner = SimulatedRunner(
            EXAMPLES_DIR / str(reference),
            run.scenario,
            self.store.run_dir(run.id),
            delay=float(os.environ.get("AGENT_DEV_SIM_DELAY", "1")),
        )
        self.event(f"{role.title} is working ({request.model}, {request.effort}, simulated)")
        started = time.monotonic()
        result = runner.run(request)
        run.agent_calls += 1
        run.usage.append(
            CallRecord(
                role=role.title,
                stage=stage.key,
                model=request.model,
                effort=request.effort,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                seconds=round(time.monotonic() - started, 1),
            )
        )
        self.store.save(run)
        return result

    # --- the accepted result ---

    def deliver(self) -> Outcome:
        run, repo = self.run, Path(self.run.repo)
        if not run.delivered_branch:
            run.delivered_branch = free_branch(repo, run.branch)
            self.store.save(run)
        ctx = StageContext(run, self.store, load_profile(self.clone))
        STAGES["delivery"].write(ctx, run.iterations["delivery"])
        commit_all(self.clone, f"agent-dev: accepted (run {run.id})")
        fetch_branch(repo, self.clone, run.branch, run.delivered_branch)
        return Outcome("delivered", run.delivered_branch)
