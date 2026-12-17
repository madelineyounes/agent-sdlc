from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess  # nosec B404: Runs the builder's required checks without a shell.
import sys
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from coordinator.runners import runner_environment
from coordinator.store import BoardTask, CheckResult, Store
from coordinator.worktrees import allocate_worktree, git

CHECK_TIMEOUT = 900
OUTPUT_LIMIT = 20_000
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|specs?|fixtures|(__)?snapshots(__)?)/"
    r"|(^|/)(conftest\.py|test_[^/]*|[^/]*[._-](test|spec)\.[^/]+)$",
    re.IGNORECASE,
)


def board_task(store: Store, project: str, task: str) -> BoardTask:
    approved = store.get_spec(project).approved
    tasks = store.board_tasks(project, approved.number) if approved else ()
    match = next((candidate for candidate in tasks if candidate.id == task), None)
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


def changed_tests(repository: Path, baseline: str, commit: str) -> tuple[str, ...]:
    """List test files that differ, so a weakened test is visible before approval."""
    words = {"A": "added", "D": "deleted"}
    options = ("--name-status", "--no-renames", "-z", "--end-of-options")
    fields = git(repository, "diff", *options, baseline, commit, "--").split("\0")
    pairs = zip(fields[::2], fields[1::2], strict=False)
    return tuple(
        f"{words.get(status, 'changed')} {path}"
        for status, path in pairs
        if TEST_FILE.search(path)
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
            passed, output = _run_check(check.command, worktree)
            changed = git(worktree, "status", "--porcelain", "--untracked-files=no")
            if changed or git(worktree, "rev-parse", "HEAD") != commit:
                passed = False
                output += "\nThe check changed the code it was testing."
                git(worktree, "checkout", "--force", "--detach", commit)
            status = "passed" if passed else "failed"
            result = CheckResult(
                check.name, check.command, status, output[-OUTPUT_LIMIT:]
            )
            store.save_check_result(project, task, commit, result)
    finally:
        with suppress(ValueError):
            git(repository, "worktree", "remove", "--force", str(worktree))
    return store.check_results(project, task, commit)


def pomona_suite(
    store: Store, project: str, task: str, baseline: str, commit: str
) -> dict:
    """Export a Pomona coding suite. Results on the baseline classify each check."""
    before = store.check_results(project, task, baseline)
    if any(result.status not in ("passed", "failed") for result in before):
        raise ValueError("Verify the starting commit with the same checks first.")
    fixes = [result.name for result in before if result.status == "failed"]
    kept = [result.name for result in before if result.status == "passed"]
    if not fixes or not kept:
        raise ValueError(
            "Pomona needs a check that fails on the starting commit and one that passes."
        )
    after = store.check_results(project, task, commit)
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
    approve = command("approve", "Approve a commit whose checks all passed.")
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
            store.approve_candidate(project, task, commit, options.launch)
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
