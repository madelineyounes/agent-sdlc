from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path
from threading import Thread, current_thread
from uuid import uuid4

from coordinator.candidates import collect, publish
from coordinator.runners import (
    Limits,
    Runner,
    RunnerEvent,
    RunRequest,
    Session,
)
from coordinator.slots import run_in_slot
from coordinator.store import Attempt, BoardTask, SpecRevision, Store, spec_criteria
from coordinator.worktrees import allocate_worktree, git


def allowed_checkout(value: str, root: Path) -> str:
    """Accept a folder from the browser only if it is inside the allowed one."""
    # Links are resolved first, so one inside the folder cannot lead out of it.
    allowed = os.path.join(os.path.realpath(root), "")
    path = os.path.realpath(os.path.expanduser(value))
    if not path.startswith(allowed):
        raise ValueError(
            f"Choose a checkout inside {allowed}, or restart Arachne with --checkouts"
            " and another folder."
        )
    return find_checkout(path)


def find_checkout(value: str) -> str:
    """Resolve the top folder of a local Git checkout."""
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Enter the full path of a local Git checkout.")
    try:
        return git(path, "rev-parse", "--show-toplevel")
    except ValueError as error:
        raise ValueError("That folder is not a Git checkout.") from error


def task_brief(task: BoardTask, spec: SpecRevision) -> str:
    """Describe one task to a runner using only what the builder approved."""
    criteria = spec_criteria(spec.criteria)
    met = [f"- {key}: {criteria[key]}" for key in task.criteria if key in criteria]
    checks = [
        f"- {check.name}: {check.command or 'a person reviews this'}"
        for check in task.checks
        if check.approved
    ]
    sections = [
        ("Task", [task.title]),
        ("Goal", [task.goal] if task.goal else []),
        ("Acceptance criteria", met),
        ("Checks that will run on your work", checks),
        ("User journey for the whole project", [spec.journey]),
        ("Limits", ["Work only in this directory. Do not push or open pull requests."]),
    ]
    return "\n\n".join(f"{name}\n" + "\n".join(rows) for name, rows in sections if rows)


class Attempts:
    """Start attempts in background threads and save everything they report."""

    def __init__(self, store: Store, runners: dict[str, Runner]):
        self.store = store
        self.runners = runners
        self.closing = False
        self.live: dict[Thread, Session | None] = {}

    def start(
        self,
        project: str,
        revision: int,
        task_id: str,
        runner_id: str,
        *,
        retry: int = 0,
    ) -> None:
        runner = self.runners.get(runner_id)
        if runner is None:
            raise ValueError("Choose a listed runner.")
        checkout = self.store.checkout(project)
        if not checkout:
            raise ValueError("Set the project's local checkout first.")
        repository = Path(find_checkout(checkout))
        info = runner.describe()
        if not info.available:
            raise ValueError(info.detail)
        limits = self.store.run_limits(project)
        if limits.dollars and not info.spend_limit:
            raise ValueError(
                f"{info.name} does not support a spend limit. Set it to 0 or choose"
                " another runner."
            )
        key = uuid4()
        root = repository.parent / f"{repository.name}-attempts"
        attempt = Attempt(
            str(key),
            task_id,
            "",
            "queued",
            runner=info.name,
            version=info.version,
            worktree=str(root / str(key)),
            starting_commit=git(repository, "rev-parse", "HEAD"),
            retry=retry,
        )
        # Saved before anything launches, so a crash from here on can be found.
        task, spec = self.store.create_attempt(project, revision, attempt, os.getpid())
        try:
            worktree = allocate_worktree(repository, root, key, attempt.starting_commit)
        except (OSError, ValueError) as error:
            self._fail(project, attempt.id, error)
            self.store.release_slot(attempt.id)
            raise
        request = RunRequest(
            attempt.id,
            worktree,
            task_brief(task, spec),
            Limits(limits.minutes, limits.quiet_minutes, limits.dollars),
        )
        args = (project, task_id, runner_id, request, retry)
        thread = Thread(target=self._run, args=args, daemon=True)
        self.live[thread] = None
        thread.start()

    def _find(self, project: str, revision: int, key: str) -> tuple[BoardTask, Attempt]:
        for task in self.store.board_tasks(project, revision):
            for attempt in task.attempts:
                if attempt.id == key:
                    return task, attempt
        raise ValueError("Choose an attempt from this board.")

    def collect(
        self, project: str, revision: int, key: str, allowed: tuple[str, ...] = ()
    ) -> None:
        """Turn a finished attempt's work into a commit and branch."""
        task, attempt = self._find(project, revision, key)
        if attempt.status != "succeeded":
            raise ValueError("Only an attempt that succeeded has work to collect.")
        if attempt.result and attempt.result.outcome in ("candidate", "no changes"):
            return
        result = collect(task, attempt, allowed)
        self.store.save_attempt_result(project, key, result)

    def publish(self, project: str, revision: int, key: str, commit: str) -> None:
        """Push the commit the builder approved and open its draft pull request."""
        task, attempt = self._find(project, revision, key)
        result = attempt.result
        if result is None or result.outcome != "candidate" or result.commit != commit:
            raise ValueError("Reload the board. This attempt has no such candidate.")
        url = publish(Path(self.store.checkout(project)), task, result)
        self.store.save_pull_link(project, task.id, url)

    def _collect_finished(self, project: str, key: str) -> None:
        # The builder may have approved a newer revision while this attempt ran.
        approved = self.store.get_spec(project).approved
        if approved is not None:
            task, attempt = self._find(project, approved.number, key)
            self.store.save_attempt_result(project, key, collect(task, attempt))

    def _retry(self, project: str, task: str, runner: str, retry: int) -> None:
        """Try a failed task again, up to the limit the builder set."""
        approved = self.store.get_spec(project).approved
        if self.closing or approved is None:
            return
        if retry < self.store.run_limits(project).retries:
            with suppress(OSError, ValueError):
                self.start(project, approved.number, task, runner, retry=retry + 1)

    def _run(
        self,
        project: str,
        task_id: str,
        runner_id: str,
        request: RunRequest,
        retry: int,
    ) -> None:
        thread = current_thread()

        def started(session: Session) -> None:
            self.live[thread] = session
            if self.closing:
                session.close()

        failed = False
        try:
            for event in run_in_slot(
                self.store,
                self.runners[runner_id],
                request,
                "worker",
                started=started,
            ):
                failed = event.kind == "failed"
                if event.kind == "succeeded":
                    self._collect_finished(project, request.attempt)
                self.store.record_event(project, event)
        except Exception as error:  # noqa: BLE001 - A thread has no caller to tell.
            self._fail(project, request.attempt, error)
        self.live[thread] = None
        try:
            if failed:
                self._retry(project, task_id, runner_id, retry)
        finally:
            del self.live[thread]

    def _fail(self, project: str, attempt: str, error: Exception) -> None:
        self.store.record_event(
            project, RunnerEvent("failed", attempt, None, str(error)[:500])
        )

    def close(self) -> None:
        """Stop every running session and wait for its last event to be saved."""
        self.closing = True
        for thread, session in list(self.live.items()):
            if session is not None:
                with suppress(OSError):
                    session.close()
                thread.join(timeout=15)
