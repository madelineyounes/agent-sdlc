from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess  # nosec B404: Runs the builder's required checks without a shell.
import sys
import time
from contextlib import suppress
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

from coordinator.runners import runner_environment
from coordinator.store import BoardTask, Check, CheckResult, IntegrationProblem, Store
from coordinator.worktrees import allocate_worktree, changed_files, contains, git

CHECK_TIMEOUT = 900
OUTPUT_LIMIT = 20_000
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|specs?|fixtures|(__)?snapshots(__)?)/"
    r"|(^|/)(conftest\.py|test_[^/]*|[^/]*[._-](test|spec)\.[^/]+)$",
    re.IGNORECASE,
)


def approved_tasks(store: Store, project: str) -> dict[str, BoardTask]:
    approved = store.get_spec(project).approved
    tasks = store.board_tasks(project, approved.number) if approved else ()
    return {task.id: task for task in tasks}


def board_task(store: Store, project: str, task: str) -> BoardTask:
    match = approved_tasks(store, project).get(task)
    if match is None:
        raise ValueError("Choose a task from the approved spec.")
    return match


def _run_check(command: str, worktree: Path) -> tuple[bool, str]:
    try:
        result = subprocess.run(  # nosec B603: Split arguments from the approved task.
            shlex.split(command),
            cwd=worktree,
            env=runner_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CHECK_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Stopped after {CHECK_TIMEOUT} seconds."
    except (OSError, ValueError) as error:
        return False, f"Could not run the check: {error}"
    return result.returncode == 0, result.stdout


def _checked(check: Check, worktree: Path, commit: str) -> CheckResult:
    """Run one check, and fail it if it changed the code it was testing."""
    began = time.monotonic()
    passed, output = _run_check(check.command, worktree)
    seconds = round(time.monotonic() - began, 1)
    changed = git(worktree, "status", "--porcelain", "--untracked-files=no")
    if changed or git(worktree, "rev-parse", "HEAD") != commit:
        passed = False
        output += "\nThe check changed the code it was testing."
        git(worktree, "checkout", "--force", "--detach", commit)
    status = "passed" if passed else "failed"
    return CheckResult(
        check.name, check.command, status, output[-OUTPUT_LIMIT:], seconds
    )


def changed_tests(repository: Path, baseline: str, commit: str) -> tuple[str, ...]:
    """List test files that differ, so a weakened test is visible before approval."""
    return tuple(
        change
        for change in changed_files(repository, baseline, commit)
        if TEST_FILE.search(change.partition(" ")[2])
    )


def verify(
    store: Store,
    project: str,
    task: str,
    repository: Path,
    root: Path,
    commit: str,
    baseline: str,
) -> tuple[CheckResult, ...]:
    """Run a task's commands in a fresh checkout of one commit and save the results."""
    checks = board_task(store, project, task).checks
    worktree = allocate_worktree(repository, root, uuid4(), commit)
    try:
        files = changed_tests(repository, baseline, commit)
        store.save_test_changes(project, task, commit, baseline, files)
        for check in checks:
            if not check.command or not check.approved:
                continue
            result = _checked(check, worktree, commit)
            store.save_check_result(project, task, commit, result)
    finally:
        with suppress(ValueError):
            git(repository, "worktree", "remove", "--force", str(worktree))
    return store.check_results(project, task, commit)


def _integration_branch(project: str) -> str:
    return f"refs/heads/arachne/integration-{project[:8]}"


def integration_commit(repository: Path, project: str) -> str:
    """Return the commit that combines all approved work, or "" before any."""
    # for-each-ref prints nothing for a missing branch, so a real Git error shows.
    options = ("--format=%(objectname)", _integration_branch(project))
    return git(repository, "for-each-ref", *options)


def _conflict(
    worktree: Path, commit: str, included: dict[str, str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """List the conflicting files and the approved tasks that changed them."""
    output = git(worktree, "diff", "--name-only", "--diff-filter=U", "-z")
    files = {name for name in output.split("\0") if name}
    tasks = []
    for task, approved in included.items():
        base = git(worktree, "merge-base", commit, approved)
        changes = changed_files(worktree, base, approved)
        if files & {change.partition(" ")[2] for change in changes}:
            tasks.append(task)
    return tuple(sorted(files)), tuple(tasks)


def _combined_failures(
    store: Store, project: str, tasks: list[BoardTask], worktree: Path
) -> tuple[str, ...]:
    """Run every included task's commands again on the combined commit."""
    commit = git(worktree, "rev-parse", "HEAD")
    done: dict[str, CheckResult] = {}
    failures = []
    for task in tasks:
        for check in task.checks:
            # A person's review applies to the commit they looked at.
            if not check.command or not check.approved:
                continue
            if check.command not in done:
                done[check.command] = _checked(check, worktree, commit)
            result = replace(done[check.command], name=check.name)
            store.save_check_result(project, task.id, commit, result)
            if check.required and result.status == "failed":
                failures.append(f"{task.title}: {check.name}")
    return tuple(failures)


def integrate(
    store: Store, project: str, task_id: str, commit: str, launch: str
) -> None:
    """Approve one verified commit once it works with all other approved work."""
    if not launch.strip():
        raise ValueError("Enter the command that opens the prototype.")
    task = board_task(store, project, task_id)
    store.require_passing(project, task_id, commit)
    if not store.checkout(project):
        raise ValueError("Set the project's local checkout on its board first.")
    repository = Path(store.checkout(project))
    before = integration_commit(repository, project)
    # Work from a task that a newer spec dropped stays in, but its checks are gone.
    tasks = approved_tasks(store, project)
    included = {
        key: approved
        for key, approved in store.approved_commits(project).items()
        if key in tasks and key != task_id
        if before and contains(repository, before, approved)
    }
    others = [tasks[key] for key in included]
    for other in others:
        if not all(check.approved for check in other.checks if check.required):
            raise ValueError(f"Approve the checks for {other.title} first.")
    root = repository.parent / f"{repository.name}-attempts"
    start = before or git(repository, "rev-parse", "HEAD")
    worktree = allocate_worktree(repository, root, uuid4(), start)

    def refuse(kind: str, tasks: tuple[str, ...], details: tuple[str, ...], why: str):
        problem = IntegrationProblem(commit, kind, tasks, details)
        store.save_integration_problem(project, task_id, problem)
        listed = ", ".join(details)
        return ValueError(f"{why}: {listed}. The integration branch is unchanged.")

    try:
        message = f"Combine {task.title}\n\nArachne task {task_id}"
        try:
            git(worktree, "merge", "--no-ff", "--no-gpg-sign", "-m", message, commit)
        except ValueError:
            files, clashing = _conflict(worktree, commit, included)
            if not files:
                raise
            raise refuse(
                "conflict", clashing, files, "This work conflicts with approved work in"
            ) from None
        failures = _combined_failures(store, project, [*others, task], worktree)
        if failures:
            keys = tuple(included)
            raise refuse("checks", keys, failures, "Checks fail on the combined work")
        combined = git(worktree, "rev-parse", "HEAD")
        # Naming the old commit makes Git refuse if another approval got in first.
        branch = _integration_branch(project)
        old = before or "0" * len(combined)
        git(repository, "update-ref", branch, combined, old)
        try:
            store.approve_candidate(project, task_id, commit, launch)
        except ValueError:
            # The task changed while its checks ran, so take the work out again.
            undo = [branch, before, combined] if before else ["-d", branch, combined]
            git(repository, "update-ref", *undo)
            raise
    finally:
        with suppress(ValueError):
            git(repository, "worktree", "remove", "--force", str(worktree))


def pomona_suite(
    store: Store, project: str, task: str, baseline: str, commit: str
) -> dict:
    """Export a Pomona coding suite. Results on the baseline classify each check."""
    required = {
        check.name
        for check in board_task(store, project, task).checks
        if check.required
    }
    before = tuple(
        result
        for result in store.check_results(project, task, baseline)
        if result.name in required
    )
    if any(result.status not in ("passed", "failed") for result in before):
        raise ValueError("Verify the starting commit with the same checks first.")
    fixes = [result.name for result in before if result.status == "failed"]
    kept = [result.name for result in before if result.status == "passed"]
    if not fixes or not kept:
        raise ValueError(
            "Pomona needs a check that fails on the starting commit and one that passes."
        )
    after = tuple(
        result
        for result in store.check_results(project, task, commit)
        if result.name in required
    )
    return {
        "source": "arachne",
        "metrics": ["patch-verification"],
        "cases": [
            {
                "id": task,
                "expected": {"fail_to_pass": fixes, "pass_to_pass": kept},
                "run": {
                    "starting_commit": baseline,
                    "commit": commit,
                    "verification": {
                        result.name: result.status
                        if result.status in ("passed", "failed")
                        else "not_run"
                        for result in after
                    },
                },
            }
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify and approve a candidate.")
    parser.add_argument("--db", type=Path, default=Path("agent-sdlc.sqlite3"))
    parser.add_argument("--project", required=True, help="Project ID from its URL.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tasks", help="List task IDs.")

    def command(name: str, text: str, *, commit: bool = True):
        added = commands.add_parser(name, help=text)
        added.add_argument("task")
        if commit:
            added.add_argument("commit", help="Full commit ID.")
        return added

    run = command("run", "Run the required checks on a commit.")
    launch = command("launch", "Check out the approved commit.", commit=False)
    for added in (run, launch):
        added.add_argument("--repository", type=Path, default=Path())
        added.add_argument("--worktree-root", type=Path, required=True)
    run.add_argument(
        "--baseline", required=True, help="Starting commit, to list changed tests."
    )
    review = command("review", "Record a person's review of a check.")
    review.add_argument("check")
    review.add_argument("result", choices=("passed", "failed"))
    review.add_argument("--note", required=True)
    command("report", "Show the results for a commit.")
    approve = command(
        "approve", "Approve a verified commit and combine it with other approved work."
    )
    approve.add_argument("--launch", required=True, help="Command that opens it.")
    export = command("export", "Print a Pomona coding suite.")
    export.add_argument("--baseline", required=True, help="Verified starting commit.")
    options = parser.parse_args()
    store = Store(options.db)
    project = options.project
    try:
        if options.command == "tasks":
            approved = store.get_spec(project).approved
            for row in store.board_tasks(project, approved.number) if approved else ():
                print(row.id, row.title)
            return 0
        task = options.task
        if options.command == "launch":
            candidate = store.approved_candidate(project, task)
            worktree = allocate_worktree(
                options.repository, options.worktree_root, uuid4(), candidate.commit
            )
            result = {**asdict(candidate), "directory": str(worktree)}
            print(json.dumps(result, indent=2))
            return 0
        commit = options.commit
        if options.command == "export":
            suite = pomona_suite(store, project, task, options.baseline, commit)
            print(json.dumps(suite, indent=2))
            return 0
        if options.command == "run":
            repository, root = options.repository, options.worktree_root
            verify(store, project, task, repository, root, commit, options.baseline)
        elif options.command == "review":
            result = CheckResult(options.check, "", options.result, options.note)
            store.save_check_result(project, task, commit, result)
        elif options.command == "approve":
            integrate(store, project, task, commit, options.launch)
        results = store.check_results(project, task, commit)
        report = {
            "commit": commit,
            "changed_tests": store.test_changes(project, task, commit),
            "checks": [asdict(result) for result in results],
        }
        print(json.dumps(report, indent=2))
        passed = results and all(result.status == "passed" for result in results)
        return 0 if passed else 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
