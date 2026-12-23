"""Verify, approve, and open candidates for the browser, in background threads."""

from __future__ import annotations

import math
import re
import shlex
import subprocess  # nosec B404: Opens the prototype the builder asked for.
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryFile
from threading import Lock, Thread
from typing import IO, TYPE_CHECKING
from uuid import uuid4

from coordinator.attempts import first_start, last_candidate
from coordinator.runners import end_process, runner_environment
from coordinator.verification import integrate, verify
from coordinator.worktrees import allocate_worktree, changed_files, git

if TYPE_CHECKING:
    from collections.abc import Callable

    from coordinator.store import Attempt, BoardTask, CheckResult, Store

SHOWN_OUTPUT = 4_000
DIFF_LIMIT = 200_000
LOCAL_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\])(?::\d+)?(?:/[^\s'\"<>]*)?"
)


@dataclass
class Prototype:
    commit: str
    directory: Path
    process: subprocess.Popen
    log: IO[bytes]
    # A live preview runs in an attempt's own worktree, which stays when it stops.
    owned: bool = True

    def describe(self) -> dict:
        size = self.log.seek(0, 2)
        self.log.seek(max(0, size - SHOWN_OUTPUT))
        output = self.log.read().decode("utf-8", "replace")
        found = LOCAL_URL.search(output)
        return {
            "commit": self.commit,
            "directory": str(self.directory),
            "running": self.process.poll() is None,
            "exit": self.process.returncode,
            "output": output,
            # A server that listens everywhere is opened through this computer.
            "url": re.sub(r"0\.0\.0\.0|\[::\]", "localhost", found[0]) if found else "",
        }


def _command(launch: str) -> list[str]:
    try:
        command = shlex.split(launch)
    except ValueError as error:
        raise ValueError(f"The command could not be read: {error}") from error
    if not command:
        raise ValueError("Enter the command that opens the prototype.")
    return command


class Reviews:
    """Hold what is running now. Results are saved in the store as they arrive."""

    def __init__(self, store: Store):
        self.store = store
        self.lock = Lock()
        self.busy: dict[tuple[str, str], tuple[str, Thread]] = {}
        self.errors: dict[tuple[str, str], tuple[str, str]] = {}
        self.prototypes: dict[tuple[str, str], Prototype] = {}
        self.files: dict[tuple[str, str], tuple[str, ...]] = {}

    def candidate(
        self, project: str, revision: int, key: str, commit: str
    ) -> tuple[BoardTask, Attempt]:
        """Find the latest candidate, and refuse a commit the builder did not see."""
        for task in self.store.board_tasks(project, revision):
            attempt = last_candidate(task)
            if task.id == key and attempt and attempt.result.commit == commit:
                return task, attempt
        raise ValueError("Reload the board. This is not the task's latest candidate.")

    def _repository(self, project: str) -> Path:
        checkout = self.store.checkout(project)
        if not checkout:
            raise ValueError("Set the project's local checkout first.")
        return Path(checkout)

    def _begin(
        self, project: str, task: str, commit: str, kind: str, work: Callable[[], None]
    ) -> None:
        key = (project, task)

        def run() -> None:
            error = ""
            try:
                work()
            except Exception as failure:  # noqa: BLE001 - A thread has no caller to tell.
                error = str(failure)[:2_000]
            with self.lock:
                self.errors[key] = (commit, error)
                del self.busy[key]

        with self.lock:
            if key in self.busy:
                raise ValueError("This task's checks are already running.")
            thread = Thread(target=run, daemon=True)
            self.busy[key] = (kind, thread)
            self.errors.pop(key, None)
        thread.start()

    def check(self, project: str, revision: int, key: str, commit: str) -> None:
        """Run the approved commands on a candidate."""
        task, attempt = self.candidate(project, revision, key, commit)
        if not any(check.command and check.approved for check in task.checks):
            raise ValueError("Approve a check with a command first.")
        repository = self._repository(project)
        root = repository.parent / f"{repository.name}-attempts"
        args = (self.store, project, key, repository, root, commit)
        work = partial(verify, *args, first_start(task, attempt))
        self._begin(project, key, commit, "checking", work)

    def approve(
        self, project: str, revision: int, key: str, commit: str, launch: str
    ) -> None:
        """Combine a verified candidate with the other approved work."""
        self.candidate(project, revision, key, commit)
        # Say what blocks approval now, not after the combined checks have run.
        self.store.require_passing(project, key, commit)
        work = partial(integrate, self.store, project, key, commit, launch)
        self._begin(project, key, commit, "approving", work)

    def record(
        self, project: str, revision: int, key: str, commit: str, result: CheckResult
    ) -> None:
        """Save a person's review of a check that has no command."""
        self.candidate(project, revision, key, commit)
        self.store.save_check_result(project, key, commit, result)

    def diff(self, project: str, revision: int, key: str, commit: str) -> dict:
        """Return a candidate's changes since the task's work began."""
        task, attempt = self.candidate(project, revision, key, commit)
        starting = first_start(task, attempt)
        options = ("--no-color", "--no-ext-diff", "--no-textconv", "--end-of-options")
        text = git(self._repository(project), "diff", *options, starting, commit, "--")
        return {"diff": text[:DIFF_LIMIT], "cut": len(text) > DIFF_LIMIT}

    def open(
        self, project: str, revision: int, key: str, commit: str, launch: str
    ) -> None:
        """Run the builder's command in a fresh checkout of one commit."""
        self.candidate(project, revision, key, commit)
        command = _command(launch)
        self.stop(project, key)
        repository = self._repository(project)
        root = repository.parent / f"{repository.name}-attempts"
        directory = allocate_worktree(repository, root, uuid4(), commit)
        self._launch(project, key, command, commit, directory, owned=True)

    def preview(self, project: str, attempt: Attempt, launch: str) -> None:
        """Run the builder's command in a running attempt's worktree, unchecked."""
        command = _command(launch)
        directory = Path(attempt.worktree)
        if not directory.is_dir():
            raise ValueError("This attempt has no worktree to preview.")
        key = f"live:{attempt.id}"
        self.stop(project, key)
        self._launch(
            project, key, command, attempt.starting_commit, directory, owned=False
        )

    def live(self, project: str) -> dict[str, dict]:
        """Describe each live preview by its attempt."""
        with self.lock:
            found = {
                key[1].removeprefix("live:"): prototype.describe()
                for key, prototype in self.prototypes.items()
                if key[0] == project and key[1].startswith("live:")
            }
        return found

    def _launch(
        self,
        project: str,
        key: str,
        command: list[str],
        commit: str,
        directory: Path,
        *,
        owned: bool,
    ) -> None:
        log = TemporaryFile()  # noqa: SIM115 - Stays open while the prototype runs.
        try:
            process = subprocess.Popen(  # nosec B603: The builder's command, no shell.
                command,
                cwd=directory,
                env={**runner_environment(), "PYTHONUNBUFFERED": "1"},
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as error:
            log.close()
            if owned:
                self._discard(project, directory)
            raise ValueError(f"The prototype did not start: {error}") from error
        found = Prototype(commit, directory, process, log, owned)
        with self.lock:
            self.prototypes[(project, key)] = found

    def stop(self, project: str, key: str) -> None:
        with self.lock:
            prototype = self.prototypes.pop((project, key), None)
        if prototype:
            end_process(prototype.process)
            prototype.log.close()
            if prototype.owned:
                self._discard(project, prototype.directory)

    def _discard(self, project: str, directory: Path) -> None:
        with suppress(OSError, ValueError):
            repository = self._repository(project)
            git(repository, "worktree", "remove", "--force", str(directory))

    def _files(self, project: str, attempt: Attempt, starting: str) -> tuple[str, ...]:
        """List every changed file, including work before the builder sent it back."""
        commit = attempt.result.commit
        if starting == attempt.starting_commit:
            return attempt.result.files
        if (starting, commit) not in self.files:
            try:
                found = changed_files(self._repository(project), starting, commit)
            except (OSError, ValueError):
                return attempt.result.files
            self.files[(starting, commit)] = found
        return self.files[(starting, commit)]

    def import_pomona(
        self, project: str, revision: int, key: str, commit: str, report: dict
    ) -> None:
        self.candidate(project, revision, key, commit)
        if (
            not isinstance(report, dict)
            or report.get("schema_version") != 1
            or not isinstance(report.get("cases"), list)
        ):
            raise ValueError("Choose a Pomona version 1 report.")
        cases = [
            case
            for case in report["cases"]
            if isinstance(case, dict)
            and case.get("id") == key
            and isinstance(case.get("run"), dict)
            and case["run"].get("commit") == commit
        ]
        if len(cases) != 1:
            raise ValueError(
                "The report must contain one case for this task and exact commit."
            )
        metrics = cases[0].get("metrics")
        if not isinstance(metrics, dict) or not 1 <= len(metrics) <= 40:
            raise ValueError("The report must contain metric results.")
        scores = []
        for name, result in metrics.items():
            if (
                not isinstance(name, str)
                or not name
                or len(name) > 120
                or not isinstance(result, dict)
            ):
                raise ValueError("Invalid metric result.")
            score = result.get("score")
            if score is not None and (
                type(score) not in (int, float)
                or not -1e308 <= score <= 1e308
                or not math.isfinite(score)
            ):
                raise ValueError("Metric scores must be finite numbers or unknown.")
            status = result.get("status", "unknown")
            if not isinstance(status, str) or len(status) > 40:
                raise ValueError("Invalid metric status.")
            scores.append({"name": name, "score": score, "status": status})
        self.store.save_pomona_report(project, key, commit, {"metrics": scores})

    def _check_rows(self, project: str, task: BoardTask, commit: str) -> list[dict]:
        definitions = {(check.name, check.command): check for check in task.checks}
        rows = []
        for result in self.store.check_results(project, task.id, commit):
            check = definitions.get((result.name, result.command))
            row = asdict(replace(result, output=result.output[-SHOWN_OUTPUT:]))
            if check:
                row.update(
                    kind=check.kind, criteria=check.criteria, required=check.required
                )
            rows.append(row)
        return rows

    def describe(self, project: str, tasks: tuple[BoardTask, ...]) -> dict[str, dict]:
        """Describe each task's latest candidate with its evidence."""
        launches = self.store.launch_commands(project)
        usual = next(reversed(launches.values()), "")
        described = {}
        for task in tasks:
            attempt = last_candidate(task)
            if attempt is None or attempt.result is None:
                continue
            commit, key = attempt.result.commit, (project, task.id)
            with self.lock:
                kind, _ = self.busy.get(key, ("", None))
                failed, error = self.errors.get(key, ("", ""))
                prototype = self.prototypes.get(key)
                running = prototype.describe() if prototype else None
            starting = first_start(task, attempt)
            described[task.id] = {
                "attempt": attempt.id,
                "commit": commit,
                "starting": starting,
                "files": self._files(project, attempt, starting),
                "approved": task.approved_commit == commit,
                "launch": launches.get(task.id, usual),
                "busy": kind,
                "error": error if failed == commit else "",
                "checks": self._check_rows(project, task, commit),
                "pomona": self.store.pomona_report(project, task.id, commit),
                "earlier_checks": {
                    earlier.id: self._check_rows(project, task, earlier.result.commit)
                    for earlier in task.attempts
                    if earlier.id != attempt.id
                    and earlier.result
                    and earlier.result.commit
                },
                "changed_tests": self.store.test_changes(project, task.id, commit),
                "prototype": running,
            }
        return described

    def close(self) -> None:
        """Stop every prototype and let running checks finish saving."""
        for project, key in list(self.prototypes):
            self.stop(project, key)
        for _, thread in list(self.busy.values()):
            thread.join(timeout=15)
