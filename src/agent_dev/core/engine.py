"""Move a run forward: stage, gate, next step. Runs in a worker process, one per run."""

from __future__ import annotations

import os
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel

from agent_dev.agents import fence
from agent_dev.agents.claude import ClaudeRunner
from agent_dev.agents.codex import CodexRunner
from agent_dev.agents.roles import ROLES, Role
from agent_dev.agents.runner import AgentRequest, AgentResult, AgentRunner, Part
from agent_dev.agents.simulated import SimulatedRunner
from agent_dev.agents.skills import note as skills_note
from agent_dev.config import from_openai, load_settings
from agent_dev.core.errors import (
    CallLimitReached,
    EnvironmentFailure,
    PlanLimitReached,
    SessionLost,
)
from agent_dev.core.flow import (
    STAGE_OF_STEP,
    Move,
    Outcome,
    Reply,
    after_decision,
    after_step,
    automatic_reply,
    calls_limit_reached,
)
from agent_dev.core.models import (
    FINAL_STATUSES,
    CallRecord,
    Challenges,
    Check,
    Decision,
    DecisionRecord,
    GateResult,
    Phase,
    Progress,
    Review,
    Run,
    SkillsUsed,
    Status,
    Step,
    now,
)
from agent_dev.core.preflight import BASELINE_CHECKS, run_preflight, slugify
from agent_dev.core.store import Store
from agent_dev.paths import EXAMPLES_DIR
from agent_dev.stages import STAGES, challenges
from agent_dev.stages.base import Stage, StageContext, check_findings
from agent_dev.target import history
from agent_dev.target.commands import child_processes, stop_processes
from agent_dev.target.profile import load_profile
from agent_dev.target.workspace import (
    changed_files,
    commit_all,
    fetch_branch,
    free_branch,
    git_state,
    head,
    inspect_repo,
    put_back,
    remove_clone,
    reset_to,
    restore,
    snapshot,
)

# Questions asked after a step finished cleanly: the answer is added to that stage's document.
RECORDED_IN_DOCUMENT = (
    "questions",
    "analysis",
    "approval",
    "design_change",
    "design",
    "design_risk",
    "rounds",
    "acceptance",
)
CUT_OFF = (
    "# The last call was cut off\n\nIt ended before it answered. The files of the repository are "
    "as it left them: look at what is there, go on from that and return the whole result."
)
REFUSALS_SHOWN = 10  # of the commands that the fence around a shell stopped


def open_store() -> Store:
    return Store(load_settings().workspace_dir)


def new_run(
    repo: str, feature: str, description: str, scenario: str | None, full_auto: bool = False
) -> Run:
    settings = load_settings()
    store = Store(settings.workspace_dir)
    root = Path(repo)
    taken = [other.history_dir for other in store.list_runs() if Path(other.repo) == root]
    run = store.create(
        repo=repo,
        feature=feature,
        description=description,
        scenario=scenario,
        full_auto=full_auto,
        branch=f"feature/{slugify(feature)}",
        call_limit=settings.max_agent_calls,
        round_limit=settings.max_dev_qa_rounds,
    )
    run.history_dir = history.folder_name(root, run.created_at, slugify(feature), taken)
    store.save(run)
    store.remember_repo(root)
    store.event(run.id, "Run created, on full auto" if full_auto else "Run created")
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
            # a question that is still open: your decision could not be carried out
            status = Status.WAITING if self.run.question else Status.RUNNING
            self.run.status, self.run.message, self.run.resume_at = status, "", None
            self.store.save(self.run)
            self.event(f"Resumed at step {self.run.step}")
        elif self.run.status == Status.RUNNING and self.run.checkpoint:
            self.event("The last worker stopped in the middle of a step; going on from there")

        while self.run.status not in FINAL_STATUSES:
            try:
                if self.run.status != Status.WAITING:
                    self.step()
                elif decision := self.store.next_decision(self.run):
                    self.decide(decision)
                elif reply := automatic_reply(self.run):
                    question = self.run.question.id
                    instead = Decision(question_id=question, action=reply.action, text=reply.tell)
                    self.decide(instead, reply)
                else:
                    return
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

    def decide(self, decision: Decision, auto: Reply | None = None) -> None:
        """Go on with your decision, or with what full auto replies in your place.

        The run is saved last. Whatever stops this on the way leaves the question open, and the
        same decision is carried out again from its beginning.
        """
        before = self.run.model_copy(deep=True)
        try:
            self.carry_out(decision, auto)
        except BaseException:
            self.run = before
            raise

    def carry_out(self, decision: Decision, auto: Reply | None) -> None:
        run, question = self.run, self.run.question
        stage_key = _stage_of(run.step)
        option = next(o for o in question.options if o.action == decision.action)
        label = (auto and auto.label) or option.label
        answers = {
            field.id: decision.answers.get(field.id, "").strip() or field.default
            for field in question.fields
            if decision.action != "abandon"
        }
        run.decisions.append(
            DecisionRecord(
                stage=stage_key,
                iteration=run.iterations.get(stage_key, 0) or 1,
                kind=question.kind,
                action=decision.action,
                label=label,
                text="" if auto else decision.text,
                answers=answers,
                auto=auto is not None,
            )
        )
        self.event(f"Full auto: {label} ({question.title})" if auto else f"You chose: {label}")
        settings = load_settings()
        move = after_decision(
            run,
            decision.action,
            decision.text,
            settings.max_dev_qa_rounds,
            settings.max_agent_calls,
        )
        if question.kind in RECORDED_IN_DOCUMENT and decision.action not in ("abandon", "accept"):
            reset_to(self.clone, "HEAD")  # an earlier try may have stopped half way
            ctx = StageContext(run, self.store, load_profile(self.clone))
            if move.approve_story:
                STAGES["story"].settle(ctx, run.iterations["story"], move.look)
            self.take(move)
            STAGES[stage_key].write(ctx, run.iterations[stage_key])
            whose = "full auto" if auto else "your"
            commit_all(self.clone, f"agent-dev: {whose} decision on {stage_key} (run {run.id})")
        else:
            self.take(move)
        self.save()

    def apply(self, move: Move) -> None:
        self.take(move)
        self.save()

    def save(self) -> None:
        self.store.save(self.run)
        if self.run.status == Status.WAITING and not automatic_reply(self.run):
            self.event(f"Waiting for you: {self.run.question.title}")

    def take(self, move: Move) -> None:
        """Change the run as the move says, without saving it."""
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
        run.look = move.look or run.look
        if move.accept:
            run.accepted_at = now()

    # --- agent stages ---

    def run_stage(self, stage: Stage) -> Outcome:
        """One turn of a stage, phase by phase.

        A phase makes at most one agent call. After it the run is saved with a snapshot of the
        clone, so a pause or a crash repeats one phase and never a call that was finished.
        """
        run = self.run
        if stage.role and not run.scenario and not ROLES[stage.role].real:
            return Outcome(
                "not_available",
                f"The {ROLES[stage.role].title} is not connected to Claude yet (docs/plan.md). "
                "Pick a simulation scenario to see the whole pipeline.",
            )
        iteration = run.iterations.get(stage.key, 0) + 1
        if run.progress:
            restore(self.clone, run.checkpoint, run.progress.snapshot)
        else:
            if run.checkpoint:  # the gate turned the last try down for good: start again
                reset_to(self.clone, run.checkpoint)
                self.store.drop_outputs(run.id, stage.key, iteration)
            run.checkpoint = head(self.clone)
            first = Phase.PLAN if stage.plan_model else Phase.WORK if stage.role else Phase.GATE
            run.progress = Progress(phase=first)
            self.store.save(run)

        ctx = StageContext(run, self.store, load_profile(self.clone))
        phases = {
            Phase.PLAN: self.plan,
            Phase.WORK: self.work,
            Phase.GATE: self.gate,
            Phase.CHALLENGE: self.challenge,
            Phase.REVIEW: self.review,
            Phase.KNOWLEDGE: self.update_knowledge,
        }
        while run.progress.phase != Phase.FINISH:
            following = phases[run.progress.phase](ctx, stage, iteration)
            saved = snapshot(self.clone)
            run.progress.phase, run.progress.snapshot = following, saved
            self.store.save(run)
        return self.finish(ctx, stage, iteration)

    def result(self, stage: Stage, iteration: int) -> BaseModel | None:
        if not stage.output_model:
            return None
        return self.store.load_output(self.run.id, stage.key, iteration, stage.output_model)

    def plan(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        """The author says how it will do the job, before it changes anything. Code checks that."""
        run, progress = self.run, self.run.progress
        job = stage.assignment(ctx)
        feedback = run.feedback.get(stage.key, "")
        progress.pages = sorted({*progress.pages, *stage.known_pages(ctx)})
        skills = stage.skills(ctx, "plan")

        def ask(session: str | None) -> AgentResult:
            about = [f"# Feedback for this turn\n\n{feedback}"] if feedback else []
            known = [] if session else [stage.plan_task(ctx), *about]
            return self.call(
                stage.role,
                stage,
                "plan",
                iteration,
                system_prompt=job.prompt,
                task="\n\n".join(filter(None, [*known, progress.note, skills_note(skills)])),
                output_model=stage.plan_model,
                label="plans",
                feedback=feedback,
                resume=session,
                skills=skills,
            )

        try:
            try:
                result = ask(progress.session if progress.note else None)
            except SessionLost:
                result = ask(None)
        except (PlanLimitReached, EnvironmentFailure) as error:
            restore(self.clone, run.checkpoint, progress.snapshot)
            self.keep_for_later(stage, error.session)
            raise

        restore(self.clone, run.checkpoint, progress.snapshot)  # planning leaves no trace
        plan = result.output
        self.store.save_output(run.id, f"plan-{stage.key}", iteration, plan)
        progress.session, progress.session_cost = result.session_id, result.cost_usd
        progress.pages = sorted({*progress.pages, *result.pages})

        gate = GateResult(
            gate=f"{stage.gate_id} plan",
            stage=stage.key,
            iteration=iteration,
            attempt=progress.attempt,
        )
        stage.plan_gate(ctx, plan, gate)
        run.gates.append(gate)
        for check in gate.failures:
            self.event(f"Gate {gate.gate} failed: {check.name}")
        if not gate.passed:
            if progress.attempt > ctx.settings.max_gate_fixes:
                return Phase.FINISH
            progress.attempt += 1
            failures = "\n".join(f"- {c.name}: {c.detail}" for c in gate.failures)
            progress.note = (
                f"# Your plan did not pass the check\n\n{failures}\n\nReturn the whole plan again."
            )
            return Phase.PLAN

        progress.attempt = 1
        if stopped := stage.stopped_by(plan):  # it asks before anything is built
            self.store.save_output(run.id, stage.key, iteration, stopped)
            progress.note = ""
            return Phase.GATE
        progress.plan = stage.plan_text(ctx, plan)
        progress.note = stage.build_note(ctx, progress.plan)
        return Phase.WORK

    def work(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        """The author does its job, or reacts to what the gate or the Analyst said."""
        run, progress = self.run, self.run.progress
        job = stage.assignment(ctx)
        before = self.result(stage, iteration)
        feedback = run.feedback.get(stage.key, "")
        progress.pages = sorted({*progress.pages, *stage.known_pages(ctx)})
        skills = stage.skills(ctx, "work")
        with stage.environment(ctx) as extra:

            def ask(session: str | None) -> AgentResult:
                about = [f"# Feedback for this turn\n\n{feedback}"] if feedback else []
                # a session that goes on knows its task already
                known = [] if session else [stage.task(ctx), *about]
                return self.call(
                    stage.role,
                    stage,
                    "answer" if progress.answering else "work",
                    iteration,
                    system_prompt=job.prompt,
                    task="\n\n".join(
                        filter(None, [*known, extra, progress.note, skills_note(skills)])
                    ),
                    output_model=(
                        challenges.reply_model(job.output_model)
                        if progress.answering
                        else job.output_model
                    ),
                    label=job.label,
                    model=job.model,
                    effort=job.effort,
                    feedback=feedback,
                    resume=session,
                    skills=skills,
                )

            try:
                try:
                    result = ask(progress.session if progress.note else None)
                except SessionLost:
                    result = ask(None)
            except (PlanLimitReached, EnvironmentFailure) as error:
                self.keep_for_later(stage, error.session)
                raise

        answer = result.output
        if progress.answering:
            answer = self.take_answers(ctx, stage, iteration, answer, before)
        if answer is not before:
            kept = stage.collect(ctx, answer, result.model or job.model)
            self.store.save_output(run.id, stage.key, iteration, kept)
        progress.session, progress.session_cost = result.session_id, result.cost_usd
        progress.pages = sorted({*progress.pages, *result.pages})
        return Phase.GATE

    def keep_for_later(self, stage: Stage, session: str) -> None:
        """A call of an author with a shell that was cut off may have done most of its work: the
        next one goes on from it."""
        progress = self.run.progress
        if not session or not stage.role or not ROLES[stage.role].has_shell:
            return
        progress.session = session
        if CUT_OFF not in progress.note:
            progress.note = "\n\n".join(filter(None, [progress.note, CUT_OFF]))
        progress.snapshot = snapshot(self.clone)
        self.store.save(self.run)

    def gate(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        run, progress = self.run, self.run.progress
        gate = GateResult(
            gate=stage.gate_id, stage=stage.key, iteration=iteration, attempt=progress.attempt
        )
        stage.gate(ctx, self.result(stage, iteration), gate)
        if progress.answering:
            asked = ctx.output(f"challenge-{stage.key}", iteration, Challenges)
            challenges.check_answers(ctx.clone, gate, asked)
        run.gates.append(gate)
        for check in gate.failures:
            self.event(f"Gate {gate.gate} failed: {check.name}")
        if not gate.passed:
            return self.back_to_author(ctx, stage, gate)
        progress.answering = False
        return Phase.CHALLENGE

    def back_to_author(self, ctx: StageContext, stage: Stage, gate: GateResult) -> Phase:
        """The author gets another try, until its attempts are used up."""
        progress = self.run.progress
        if not stage.role or progress.attempt > ctx.settings.max_gate_fixes:
            return Phase.FINISH
        progress.attempt += 1
        failures = "\n".join(f"- {c.name}: {c.detail}" for c in gate.failures)
        progress.note = f"# Your result did not pass the gate\n\n{failures}"
        if progress.plan:
            progress.note += f"\n\n# The plan that you accepted\n\n{progress.plan}"
        if progress.answering:
            progress.note += "\n\nCorrect it, and answer every challenge again."
        return Phase.WORK

    def challenge(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        """The stage's challenger, usually the Analyst, questions the first good result of the
        stage, and the author must answer."""
        progress, name = self.run.progress, f"challenge-{stage.key}"
        role = ROLES[stage.challenger]
        if any(ctx.output(name, number, Challenges) for number in range(1, iteration)):
            return Phase.REVIEW
        asked = ctx.output(name, iteration, Challenges)
        if asked is None:
            wanted = stage.wants_challenge(self.result(stage, iteration))
            if not wanted or ctx.settings.mode(role.job) != "on":
                return Phase.REVIEW
            stage.write(ctx, iteration)  # the challenger reads the current document
            answer = self.call(
                role.key,
                stage,
                "challenge",
                iteration,
                system_prompt=stage.challenge_prompt(),
                task=stage.challenge_task(ctx),
                output_model=challenges.ChallengeList,
                label=f"challenges the {ROLES[stage.role].title}",
            ).output
            asked = challenges.numbered(ctx.clone, answer)
            self.store.save_output(self.run.id, name, iteration, asked)
            self.event(f"The {role.title} raised {len(asked.asked)} challenge(s) on {stage.key}")
        if not asked.asked or asked.answers:
            return Phase.REVIEW
        progress.answering, progress.attempt = True, 1
        progress.note = challenges.note_for_author(asked, role.title)
        return Phase.WORK

    def take_answers(
        self,
        ctx: StageContext,
        stage: Stage,
        iteration: int,
        reply: BaseModel,
        before: BaseModel,
    ) -> BaseModel:
        """Keep the author's answers. Returns its result: the new one, or the one it stands by."""
        name = f"challenge-{stage.key}"
        asked = ctx.output(name, iteration, Challenges)
        asked.answers = reply.answers
        new_result = reply.result is not None and reply.result != before
        new_files = bool(changed_files(self.clone, self.run.progress.snapshot))
        asked.changed = asked.changed or new_result or new_files
        self.store.save_output(self.run.id, name, iteration, asked)
        return reply.result or before

    def review(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        """An independent reviewer reads the result. In `blocking` mode it can send it back."""
        gate = self.run.latest_gate(stage.key, iteration)
        output = self.result(stage, iteration)
        if not stage.reviewer or (stage.role and not stage.wants_review(output)):
            return Phase.KNOWLEDGE
        role = ROLES[stage.reviewer]
        mode = ctx.settings.mode(role.job)
        if mode == "off" or not (self.run.scenario or role.real):
            reason = "off in Settings" if mode == "off" else "not connected to Claude yet"
            gate.checks.append(Check(name="reviewer", status="skipped", detail=reason))
            return Phase.KNOWLEDGE
        stage.write(ctx, iteration)  # the reviewer reads the current document
        result = self.call(
            role.key,
            stage,
            "review",
            iteration,
            system_prompt=stage.review_prompt(),
            task=stage.review_task(ctx),
            output_model=Review,
        )
        review = check_findings(ctx.clone, result.output)
        self.store.save_output(self.run.id, f"review-{stage.key}", iteration, review)
        high = [f.comment for f in review.findings if f.severity == "high"]
        if mode == "blocking" and high:
            detail = "; ".join(high)
            gate.checks.append(Check(name="reviewer (blocking)", status="fail", detail=detail))
            self.event(f"Gate {gate.gate} failed: reviewer (blocking)")
            return self.back_to_author(ctx, stage, gate)
        detail = f"{len(review.findings)} finding(s), {len(review.dropped)} removed"
        gate.checks.append(Check(name=f"reviewer ({mode})", status="pass", detail=detail))
        return Phase.KNOWLEDGE

    def update_knowledge(self, ctx: StageContext, stage: Stage, iteration: int) -> Phase:
        """The files of the repository that the stage keeps: agents propose, only code writes."""

        def ask(
            role: str,
            part: Part,
            system_prompt: str,
            task: str,
            output_model: type[BaseModel],
            label: str,
        ) -> BaseModel:
            result = self.call(
                role,
                stage,
                part,
                iteration,
                system_prompt=system_prompt,
                task=task,
                output_model=output_model,
                label=label,
            )
            # what it opened may be the source of what it writes
            self.run.progress.pages = sorted({*self.run.progress.pages, *result.pages})
            return result.output

        if done := stage.keep(ctx, self.result(stage, iteration), iteration, ask):
            self.event(done)
        return Phase.FINISH

    def finish(self, ctx: StageContext, stage: Stage, iteration: int) -> Outcome:
        """Write the document and commit the turn, unless the gate turned it down."""
        run = self.run
        gate = run.latest_gate(stage.key, iteration)
        stage.write(ctx, iteration)
        run.progress = None
        if not gate.passed and stage.role:
            detail = "\n".join(f"{c.name}: {c.detail}" for c in gate.failures)
            return Outcome("gate_failed", detail)  # the checkpoint stays, for a retry
        run.iterations[stage.key] = iteration
        run.feedback.pop(stage.key, None)
        if commit_all(self.clone, f"agent-dev: {stage.key} (run {run.id}, turn {iteration})"):
            self.event(f"Committed the result of {stage.key}")
        run.checkpoint = None
        return stage.outcome(ctx, self.result(stage, iteration), gate)

    # --- one agent call ---

    def runner(self, model: str = "") -> AgentRunner:
        run = self.run
        if not run.scenario:
            return CodexRunner() if from_openai(model) else ClaudeRunner(load_settings())
        reference = load_profile(self.clone).reference_feature
        return SimulatedRunner(
            EXAMPLES_DIR / str(reference),
            run.scenario,
            self.store.run_dir(run.id),
            delay=float(os.environ.get("AGENT_DEV_SIM_DELAY", "1")),
        )

    def call(
        self,
        role_key: str,
        stage: Stage,
        part: Part,
        iteration: int,
        *,
        system_prompt: str,
        task: str,
        output_model: type[BaseModel],
        label: str = "",
        model: str = "",
        effort: str = "",
        feedback: str = "",
        resume: str | None = None,
        skills: tuple[str, ...] = (),
    ) -> AgentResult:
        run = self.run
        if run.agent_calls >= run.call_limit:
            raise CallLimitReached
        settings = load_settings()  # read again: you may have changed a model in the panel
        role = ROLES[role_key]
        if role.has_shell and not run.scenario:
            fence.require(settings, self.store.workspace, self.event)
        request = AgentRequest(
            role=role,
            stage=stage.key,
            part=part,
            iteration=iteration,
            attempt=run.progress.attempt if part in ("plan", "work", "answer") else 1,
            system_prompt=system_prompt,
            task=task,
            output_model=output_model,
            cwd=self.clone,
            spec_dir=run.spec_dir,
            model=model or settings.model(role.job),
            effort=effort or settings.effort(role.job),
            timeout_seconds=settings.agent_timeout_seconds,
            feedback=feedback,
            resume=resume,
            pages=tuple(run.progress.pages),
            profile=load_profile(self.clone) if role.has_shell else None,
            skills=skills,
        )
        purpose = ", ".join(
            filter(
                None,
                [
                    label or f"{stage.key} {iteration}",
                    f"answers the {ROLES[stage.challenger].title}" if part == "answer" else "",
                    f"attempt {request.attempt}" if request.attempt > 1 else "",
                ],
            )
        )
        kind = "simulated" if run.scenario else "Codex" if from_openai(request.model) else "Claude"
        self.event(f"{role.title}: {purpose} ({request.model}, {request.effort}, {kind})")
        started = time.monotonic()
        with self.watched(role):
            result = self.runner(request.model).run(request)
        run.agent_calls += 1
        run.usage.append(
            CallRecord(
                role=role.title,
                stage=stage.key,
                task=purpose,
                model=request.model,
                answered_by=result.model if result.model != request.model else "",
                effort=request.effort,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                # a session that goes on reports what it cost from its start
                cost_usd=max(0.0, result.cost_usd - (run.progress.session_cost if resume else 0.0)),
                seconds=round(time.monotonic() - started, 1),
            )
        )
        self.store.save(run)
        if run.usage[-1].answered_by:
            self.event(f"{result.model} answered instead of {request.model}")
        if result.note:
            self.event(result.note)
        if result.skills:
            self.note_skills(stage.key, iteration, result.skills)
        for line in result.refused[:REFUSALS_SHOWN]:
            self.event(f"The fence refused the {role.title}: {line}")
        if more := len(result.refused[REFUSALS_SHOWN:]):
            self.event(f"The fence refused the {role.title} {more} more command(s)")
        return result

    def note_skills(self, stage: str, iteration: int, skills: tuple[str, ...]) -> None:
        name = f"skills-{stage}"
        used = self.store.load_output(self.run.id, name, iteration, SkillsUsed) or SkillsUsed()
        used.names = list(dict.fromkeys([*used.names, *skills]))
        self.store.save_output(self.run.id, name, iteration, used)

    @contextmanager
    def watched(self, role: Role) -> Iterator[None]:
        """Around a call of an agent with a shell: what it left running is stopped, and what it
        did to git is undone. Only the orchestrator commits."""
        if not role.has_shell:
            yield
            return
        before, processes = git_state(self.clone), child_processes()
        yours = self.your_repository()
        try:
            yield
        finally:
            if stopped := stop_processes(child_processes() - processes):
                self.event(f"Stopped {stopped} process(es) that the {role.title} left running")
            if undone := put_back(self.clone, before):
                self.event(f"Undone after the {role.title}: {', '.join(undone)}")
            if self.your_repository() != yours:
                self.event(
                    f"Your repository changed while the {role.title} worked; agent-dev did not "
                    "change it"
                )

    def your_repository(self) -> object:
        """What of your repository an agent could change, to see that it did not."""
        try:
            return inspect_repo(Path(self.run.repo))
        except EnvironmentFailure as error:
            return str(error)

    # --- the accepted result ---

    def deliver(self) -> Outcome:
        run, repo = self.run, Path(self.run.repo)
        if not run.delivered_branch:
            run.delivered_branch = free_branch(repo, run.branch)
            self.store.save(run)
        if turn := run.iterations.get("delivery"):  # a handover stops before that stage
            ctx = StageContext(run, self.store, load_profile(self.clone))
            STAGES["delivery"].write(ctx, turn)
            commit_all(self.clone, f"agent-dev: accepted (run {run.id})")
        fetch_branch(repo, self.clone, run.branch, run.delivered_branch)
        return Outcome("delivered", run.delivered_branch)
