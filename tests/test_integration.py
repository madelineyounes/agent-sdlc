import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from coordinator.attempts import Attempts
from coordinator.runners import ScriptedRunner
from coordinator.store import BoardTask, Check, Project, StaleRevision, Store
from coordinator.verification import integrate, integration_commit, verify
from coordinator.worktrees import contains

PYTHON = Path(sys.executable).as_posix()
# Passes for each change alone and fails once both are present.
LIMIT = "from pathlib import Path; assert len(list(Path().glob('part_*'))) < 2"


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = self.root / "app"
        self.repository.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.starting = self.commit({"app.py": "start", "limit.py": LIMIT})
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec("p", 1, "Agreed")
        self.store.save_checkout("p", str(self.repository))
        self.passing = Check("Runs", f'"{PYTHON}" -c "pass"')
        self.save("first")
        self.save("second")

    def git(self, *args):
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *args],
            cwd=self.repository,
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def commit(self, files, start=None):
        """Commit files on a detached copy of a commit, then return to main."""
        if start:
            self.git("checkout", "--detach", start)
        for name, text in files.items():
            (self.repository / name).write_text(text, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "Change")
        commit = self.git("rev-parse", "HEAD")
        if start:
            self.git("checkout", "main")
        return commit

    def save(self, key, *checks, prerequisites=()):
        checks = checks or (self.passing,)
        task = BoardTask(key, key.title(), (), prerequisites, False, checks=checks)
        self.store.save_board_task("p", 1, task, create=True)
        self.store.approve_checks("p", 1, key, checks)

    def approve(self, key, commit):
        root = self.root / "checks"
        verify(self.store, "p", key, self.repository, root, commit, self.starting)
        integrate(self.store, "p", key, commit, "open app")

    def task(self, key):
        return next(t for t in self.store.board_tasks("p", 1) if t.id == key)

    def combined(self):
        return integration_commit(self.repository, "p")

    def started_from(self, key):
        attempts = Attempts(self.store, {"scripted": ScriptedRunner()})
        self.addCleanup(attempts.close)
        attempts.start("p", 1, key, "scripted")
        # Its thread still writes here, so let it end before the folder goes.
        for thread in list(attempts.live):
            thread.join(timeout=30)
        return self.task(key).attempts[0].starting_commit

    def test_a_dependent_starts_from_all_approved_work(self):
        self.save("third", prerequisites=("first", "second"))
        first = self.commit({"first.py": "1"}, self.starting)
        second = self.commit({"second.py": "2"}, self.starting)
        with self.assertRaisesRegex(ValueError, "missing"):
            integrate(self.store, "p", "first", first, "open app")
        self.assertEqual(self.combined(), "")
        self.approve("first", first)
        self.approve("second", second)
        combined = self.combined()
        for commit in (first, second):
            self.assertTrue(contains(self.repository, combined, commit))
        for key in ("first", "second"):
            results = self.store.check_results("p", key, combined)
            self.assertEqual([result.status for result in results], ["passed"])
        self.assertEqual(self.started_from("third"), combined)
        self.assertEqual(self.git("rev-parse", "main"), self.starting)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.save("other")
        self.assertEqual(self.started_from("other"), self.starting)

    def test_a_confirmed_reason_is_saved_once_as_a_decision(self):
        commit = self.commit({"first.py": "1"}, self.starting)
        with self.assertRaisesRegex(ValueError, "made for this task"):
            self.store.confirm_reason("p", 1, "first", commit, "It is simple.")
        self.approve("first", commit)
        self.assertEqual(self.task("first").approved_commit, commit)
        self.store.confirm_reason("p", 1, "first", commit, "It is simple.")
        self.assertEqual(self.task("first").reasons, ((commit, "It is simple."),))
        self.assertEqual(self.task("second").reasons, ())
        with self.assertRaises(StaleRevision):
            self.store.confirm_reason("p", 1, "first", commit, "Another.")
        saved = Store(self.store.path).load_project("p").decisions
        self.assertIn("It is simple.", [decision.rationale for decision in saved])

    def test_a_conflict_names_both_tasks_and_changes_nothing(self):
        self.approve("first", self.commit({"app.py": "one"}, self.starting))
        before = self.combined()
        clash = self.commit({"app.py": "two", "b.py": ""}, self.starting)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.approve("second", clash)
        self.assertEqual(self.combined(), before)
        second = self.task("second")
        self.assertFalse(second.done)
        problem = second.problem
        self.assertEqual((problem.commit, problem.kind), (clash, "conflict"))
        self.assertEqual((problem.tasks, problem.details), (("first",), ("app.py",)))
        self.assertEqual(self.started_from("second"), before)
        self.approve("second", self.commit({"app.py": "both"}, before))
        self.assertIsNone(self.task("second").problem)
        self.assertTrue(self.task("second").done)

    def test_checks_that_fail_only_together_block_approval(self):
        limit = Check("Limit", f'"{PYTHON}" limit.py')
        self.save("third", limit)
        self.approve("third", self.commit({"part_a": ""}, self.starting))
        before = self.combined()
        with self.assertRaisesRegex(ValueError, "Third: Limit"):
            self.approve("first", self.commit({"part_b": ""}, self.starting))
        self.assertEqual(self.combined(), before)
        self.assertEqual(self.task("first").problem.kind, "checks")
        self.assertFalse(self.task("first").done)

    def test_a_task_that_changes_during_its_checks_is_taken_out_again(self):
        for key, name in (("first", "a.py"), ("second", "b.py")):
            before = self.combined()
            commit = self.commit({name: ""}, self.starting)
            refused = ValueError("The checks changed.")
            with (
                patch.object(Store, "approve_candidate", side_effect=refused),
                self.assertRaisesRegex(ValueError, "The checks changed"),
            ):
                self.approve(key, commit)
            self.assertEqual(self.combined(), before)
            self.approve(key, commit)

    def test_work_approved_before_it_was_combined_must_be_approved_again(self):
        self.save("third", prerequisites=("first",))
        first = self.commit({"first.py": "1"}, self.starting)
        self.approve("first", first)
        self.git("update-ref", "-d", "refs/heads/arachne/integration-p")
        with self.assertRaisesRegex(ValueError, "Approve First again"):
            self.started_from("third")
        integrate(self.store, "p", "first", first, "open app")
        self.assertEqual(self.started_from("third"), self.combined())


if __name__ == "__main__":
    unittest.main()
