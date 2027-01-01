import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from coordinator.attempts import Attempts, allowed_checkout, find_checkout
from coordinator.runners import QUESTION_FILE, CodexRunner, ScriptedRunner
from coordinator.store import (
    Attempt,
    AttemptResult,
    BoardTask,
    Check,
    CheckResult,
    Project,
    RunLimits,
    StaleRevision,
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

# Asks once, leaving part of its work behind, then finishes when it has an answer.
ASKING_CLI = """\
import json, pathlib, sys
if sys.argv[1:] == ["--version"]:
    print("asking fixture")
    sys.exit(0)
brief = sys.stdin.read()
session = "b1953cca-a75c-4bbb-b2d7-617633864639"
print(json.dumps({"type": "thread.started", "thread_id": session}), flush=True)
if "Answer: Blue" in brief:
    pathlib.Path("brief.txt").write_text(brief)
else:
    pathlib.Path("draft.txt").write_text("draft")
    question = {"question": "Which colour?", "recommendation": "Blue fits.",
        "options": ["Blue", "Red"], "evidence": ["docs/colours.md"]}
    pathlib.Path("arachne-question.json").write_text(json.dumps(question))
print(json.dumps({"type": "turn.completed"}), flush=True)
"""


class ResumingRunner(ScriptedRunner):
    """Remember what the last turn was given."""

    def start(self, request, resume=None):
        self.last = (request.brief, resume)
        return super().start(request, resume)


class AttemptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        repository = self.root / "app"
        repository.mkdir()
        self.git(repository, "init")
        # Collecting work commits it, which needs an author.
        self.git(repository, "config", "user.name", "Test")
        self.git(repository, "config", "user.email", "test@example.invalid")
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

    def wait_for_no_slots(self):
        for _ in range(200):
            if not self.store.active_slots():
                return
            time.sleep(0.05)
        self.fail("A slot is still in use.")

    def test_a_project_pause_blocks_launch_until_the_threshold_changes(self):
        self.attempts.start("p", 1, "first", "scripted")
        self.wait_for("succeeded")
        self.wait_for_no_slots()
        self.store.save_budget("p", 10, 50, "pause")
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE attempts SET dollars = 5 WHERE project_id = 'p'")
        with self.assertRaisesRegex(ValueError, "spending is paused"):
            self.attempts.start("p", 1, "first", "scripted")
        self.assertEqual(len(self.task("first").attempts), 1)
        self.store.save_budget("p", 10, 50, "warn")
        self.assertTrue(self.store.budget("p")["reached"])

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

    def ask(self):
        fixture = self.root / "asking.py"
        fixture.write_text(ASKING_CLI, encoding="utf-8")
        runner = CodexRunner((sys.executable, str(fixture)))
        self.attempts.runners["asking"] = runner
        self.attempts.start("p", 1, "first", "asking")
        return self.wait_for("needs_input", "failed")

    def test_a_question_pauses_its_task_and_the_answer_continues_the_work(self):
        self.save("other")
        asked = self.ask()
        self.assertEqual(asked.decision.question.options, ("Blue", "Red"))
        self.assertEqual(asked.decision.question.version, 1)
        self.assertFalse((Path(asked.worktree) / QUESTION_FILE).exists())
        self.assertEqual(self.task("first").state, "Waiting")
        self.assertEqual(self.task("second").state, "Waiting")
        self.wait_for_no_slots()
        self.attempts.start("p", 1, "other", "scripted")
        with self.assertRaisesRegex(ValueError, "Answer this task's question"):
            self.attempts.start("p", 1, "first", "asking")

        self.attempts.answer("p", 1, asked.id, "Blue", "It matches the logo.")
        done = self.wait_for("succeeded", "failed")
        self.assertEqual((done.status, done.continues), ("succeeded", asked.id))
        self.assertEqual(done.worktree, asked.worktree)
        self.assertEqual(done.starting_commit, self.starting)
        self.assertEqual(set(done.result.files), {"added brief.txt", "added draft.txt"})
        brief = (Path(done.worktree) / "brief.txt").read_text(encoding="utf-8")
        for part in ("Which colour?", "It matches the logo.", "Task\nFirst"):
            self.assertIn(part, brief)
        with self.assertRaises(StaleRevision):
            self.attempts.answer("p", 1, asked.id, "Red", "Changed my mind.")
        self.assertEqual(len(self.task("first").attempts), 2)

    def test_discussion_keeps_work_paused(self):
        asked = self.ask()
        with patch(
            "coordinator.sketch_layout.ask_structured",
            return_value=[{"reply": "Blue matches."}],
        ):
            self.attempts.follow_up("p", 1, asked.id, "Why blue?")
        [latest] = self.task("first").attempts
        self.assertEqual(latest.status, "needs_input")
        self.assertIn("Blue matches.", latest.comments[0].text)
        self.assertFalse(latest.decision.answer)

    def test_more_evidence_keeps_the_decision_unanswered(self):
        asked = self.ask()
        self.wait_for_no_slots()
        self.attempts.follow_up("p", 1, asked.id)
        done = self.wait_for("succeeded", "failed", "needs_input")
        self.assertEqual(done.continues, asked.id)
        self.assertEqual(done.worktree, asked.worktree)
        self.assertFalse(self.task("first").attempts[1].decision.answer)
        with self.assertRaises(ValueError):
            self.attempts.follow_up("p", 1, asked.id)

    def test_a_saved_answer_survives_a_restart_and_is_used_once(self):
        asked = self.ask()
        self.store.save_checkout("p", str(self.root))
        with self.assertRaisesRegex(ValueError, "Your answer is saved"):
            self.attempts.answer("p", 1, asked.id, "Blue", "It matches.")
        self.assertEqual(self.task("first").state, "Ready")
        self.store.save_checkout("p", str(self.root / "app"))

        restarted = Attempts(Store(self.store.path), self.attempts.runners)
        self.addCleanup(restarted.close)
        restarted.start("p", 1, "first", "asking")
        done = self.wait_for("succeeded", "failed")
        self.assertEqual((done.worktree, done.continues), (asked.worktree, asked.id))
        restarted.start("p", 1, "first", "scripted")
        again = self.wait_for("succeeded", "failed")
        self.assertNotEqual(again.worktree, asked.worktree)
        self.assertEqual(again.continues, "")

    def test_a_runner_that_can_resume_gets_only_the_answer(self):
        asked = self.ask()
        runner = ResumingRunner()
        runner.sessions[asked.session_id] = Path(asked.worktree)
        self.attempts.runners["asking"] = runner
        self.attempts.answer("p", 1, asked.id, "Blue", "It matches.")
        self.assertEqual(self.wait_for("succeeded", "failed").status, "succeeded")
        brief, resume = runner.last
        self.assertEqual(resume, asked.session_id)
        self.assertIn("Answer: Blue", brief)
        self.assertNotIn("Task\nFirst", brief)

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
