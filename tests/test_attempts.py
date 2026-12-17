import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coordinator.attempts import Attempts, allowed_checkout, find_checkout
from coordinator.runners import CodexRunner, ScriptedRunner
from coordinator.store import (
    Attempt,
    AttemptResult,
    BoardTask,
    Check,
    CheckResult,
    Project,
    RunLimits,
    Store,
)

WAITING_CLI = """\
import json, sys, time
if sys.argv[1:] == ["--version"]:
    print("waiting fixture")
    sys.exit(0)
session = "b1953cca-a75c-4bbb-b2d7-617633864639"
print(json.dumps({"type": "thread.started", "thread_id": session}), flush=True)
time.sleep(60)
"""


class AttemptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        repository = self.root / "app"
        repository.mkdir()
        self.git(repository, "init")
        self.git(repository, "commit", "--allow-empty", "-m", "Start")
        self.starting = self.git(repository, "rev-parse", "HEAD")
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec("p", 1, "Agreed")
        self.check = Check("Unit", "true")
        self.save("first", checks=(self.check,), criteria=("AC-1",))
        self.save("second", prerequisites=("first",))
        self.store.save_checkout("p", find_checkout(str(repository)))
        fixture = self.root / "waiting.py"
        fixture.write_text(WAITING_CLI, encoding="utf-8")
        waiting = CodexRunner((sys.executable, str(fixture)))
        self.attempts = Attempts(
            self.store, {"scripted": ScriptedRunner(), "waiting": waiting}
        )
        self.addCleanup(self.attempts.close)

    def git(self, directory, *args):
        identity = ("-c", "user.email=test@example.invalid", "-c", "user.name=Test")
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *identity, "-c", "commit.gpgsign=false", *args],
            cwd=directory,
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def save(self, key, *, create=True, done=False, prerequisites=(), **details):
        task = BoardTask(key, key.title(), (), prerequisites, done, **details)
        self.store.save_board_task("p", 1, task, create=create)

    def task(self, key):
        tasks = Store(self.store.path).board_tasks("p", 1)
        return next(task for task in tasks if task.id == key)

    def wait_for(self, *statuses):
        for _ in range(200):
            attempt = self.task("first").attempts[0]
            if attempt.status in statuses:
                return attempt
            time.sleep(0.05)
        self.fail(f"The attempt stayed {attempt.status}.")

    def test_a_ready_task_runs_in_a_worktree_and_keeps_its_history(self):
        with self.assertRaisesRegex(ValueError, "prerequisites"):
            self.attempts.start("p", 1, "second", "scripted")
        self.attempts.start("p", 1, "first", "scripted")
        attempt = self.wait_for("succeeded")
        self.assertEqual((attempt.runner, attempt.version), ("Scripted", "1"))
        self.assertEqual(attempt.starting_commit, self.starting)
        worktree = Path(attempt.worktree)
        self.assertEqual(self.git(worktree, "rev-parse", "HEAD"), self.starting)
        self.assertTrue(attempt.session_id and attempt.created_at)
        self.assertTrue(attempt.finished_at)
        kinds = [kind for kind, _, _ in attempt.events]
        self.assertEqual(kinds, ["started", "progress", "succeeded"])
        self.assertEqual(attempt.result, AttemptResult("no changes"))
        self.assertEqual(self.task("first").state, "Ready")
        self.assertEqual(self.task("second").state, "Waiting")

    def test_a_checkout_must_be_inside_the_allowed_folder(self):
        app, near = self.root / "app", self.root / "app-other"
        near.mkdir()
        self.git(near, "init")
        inside = app / "nested"
        inside.mkdir()
        self.git(inside, "init")
        found = Path(allowed_checkout(str(inside), app))
        self.assertEqual(found.resolve(), inside.resolve())
        outside = [near, app / ".." / "app-other", self.root, "relative"]
        if sys.platform != "win32":
            (app / "link").symlink_to(near)
            outside.append(app / "link")
        for value in outside:
            with self.subTest(value), self.assertRaisesRegex(ValueError, "inside"):
                allowed_checkout(str(value), app)

    def test_one_attempt_at_a_time_and_closing_stops_it(self):
        self.attempts.start("p", 1, "first", "waiting")
        self.wait_for("running")
        self.assertEqual(self.task("first").state, "In progress")
        with self.assertRaisesRegex(ValueError, "already in progress"):
            self.attempts.start("p", 1, "first", "scripted")
        self.attempts.close()
        self.assertEqual(self.wait_for("stopped").events[-1][0], "stopped")
        self.assertEqual(self.store.active_slots(), ())
        self.assertEqual(self.task("first").state, "Ready")

    def test_a_failed_attempt_is_retried_only_up_to_the_limit(self):
        fixture = self.root / "failing.py"
        fixture.write_text("import sys; print('v1'); sys.exit(len(sys.argv) > 2)")
        runner = CodexRunner((sys.executable, str(fixture)))
        self.attempts.runners["failing"] = runner
        self.store.save_run_limits("p", RunLimits(retries=2))
        self.attempts.start("p", 1, "first", "failing")
        for _ in range(200):
            attempts = self.task("first").attempts
            if attempts[0].retry == 2 and not self.attempts.live:
                break
            time.sleep(0.05)
        self.assertEqual([attempt.retry for attempt in attempts], [2, 1, 0])
        self.assertEqual({attempt.status for attempt in attempts}, {"failed"})
        self.assertTrue(all(Path(attempt.worktree).is_dir() for attempt in attempts))
        self.assertIsNone(attempts[0].dollars)

    def test_a_spend_limit_needs_a_runner_that_supports_one(self):
        self.store.save_run_limits("p", RunLimits(dollars=1))
        with self.assertRaisesRegex(ValueError, "does not support a spend limit"):
            self.attempts.start("p", 1, "first", "waiting")
        self.assertEqual(self.task("first").attempts, ())

    def test_a_crash_before_launch_leaves_an_attempt_that_is_found(self):
        attempt = Attempt("a", "first", "", "queued")
        self.store.create_attempt("p", 1, attempt, owner_pid=1)
        self.assertEqual(self.task("first").state, "In progress")
        self.store.reconcile_slots(lambda pid: False)
        self.assertEqual(self.task("first").attempts[0].status, "interrupted")
        self.assertEqual(self.task("first").state, "Ready")

    def test_a_failed_launch_is_recorded_and_frees_its_slot(self):
        self.store.save_checkout("p", str(self.root))
        with self.assertRaisesRegex(ValueError, "not a Git checkout"):
            self.attempts.start("p", 1, "first", "scripted")
        self.assertEqual(self.task("first").attempts, ())
        self.store.save_checkout("p", str(self.root / "app"))
        (self.root / "app-attempts").write_text("in the way", encoding="utf-8")
        with self.assertRaises(OSError):
            self.attempts.start("p", 1, "first", "scripted")
        self.assertEqual(self.task("first").attempts[0].status, "failed")
        self.assertEqual(self.store.active_slots(), ())

    def test_done_records_whether_evidence_or_the_builder_decided(self):
        self.store.approve_checks("p", 1, "first", (self.check,))
        passed = CheckResult("Unit", "true", "passed")
        self.store.save_check_result("p", "first", self.starting, passed)
        self.store.approve_candidate("p", "first", self.starting, "open app")
        first = self.task("first")
        self.assertEqual((first.state, first.done_by), ("Done", "evidence"))
        self.save("first", create=False, done=True, checks=(self.check,))
        self.assertEqual(self.task("first").done_by, "evidence")
        self.save("second", create=False, done=True, prerequisites=("first",))
        self.assertEqual(self.task("second").done_by, "builder")
        self.save("second", create=False, prerequisites=("first",))
        second = self.task("second")
        self.assertEqual((second.state, second.done_by), ("Ready", ""))


if __name__ == "__main__":
    unittest.main()
