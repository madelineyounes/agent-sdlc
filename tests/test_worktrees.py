import json
import subprocess  # nosec B404: Integration tests use a disposable Git repository.
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from coordinator.worktrees import allocate_worktree


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = root / "source checkout"
        self.repository.mkdir()
        self.pool = root / "attempt checkouts"
        self.git(self.repository, "init")
        self.file = self.repository / "task.txt"
        self.file.write_text("recorded base", encoding="utf-8")
        self.git(self.repository, "add", "task.txt")
        self.git(self.repository, "commit", "-m", "Record starting commit")
        self.base = self.git(self.repository, "rev-parse", "HEAD")
        self.file.write_text("newer source", encoding="utf-8")
        self.git(self.repository, "commit", "-am", "Advance source checkout")

    def git(self, directory, *args):
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            [
                "git",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "user.name=Worktree test",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=directory,
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def test_concurrent_attempts_edit_isolated_checkouts_at_the_recorded_commit(self):
        ready = Barrier(2, timeout=10)

        def worker(value):
            worktree = allocate_worktree(self.repository, self.pool, uuid4(), self.base)
            file = worktree / "task.txt"
            self.assertEqual(self.git(worktree, "rev-parse", "HEAD"), self.base)
            self.assertEqual(file.read_text(encoding="utf-8"), "recorded base")
            file.write_text(value, encoding="utf-8")
            ready.wait()
            return file.read_text(encoding="utf-8")

        with ThreadPoolExecutor(2) as workers:
            values = list(workers.map(worker, ("first edit", "second edit")))
        self.assertEqual(values, ["first edit", "second edit"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "newer source")

    def test_allocation_cannot_replace_existing_attempt_or_use_a_moving_ref(self):
        attempt = uuid4()
        worktree = allocate_worktree(self.repository, self.pool, attempt, self.base)
        file = worktree / "task.txt"
        file.write_text("existing edit", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already has a worktree"):
            allocate_worktree(self.repository, self.pool, attempt, self.base)
        self.assertEqual(file.read_text(encoding="utf-8"), "existing edit")
        with self.assertRaisesRegex(ValueError, "full Git commit ID"):
            allocate_worktree(self.repository, self.pool, uuid4(), "HEAD")

    def test_runner_cli_allocates_the_worktree_for_its_attempt(self):
        result = subprocess.run(  # nosec B603: Fixed runner command with fixture paths.
            [
                sys.executable,
                "-m",
                "coordinator.runners",
                "scripted",
                str(self.repository),
                "--starting-commit",
                self.base,
                "--worktree-root",
                str(self.pool),
                "--db",
                str(self.pool.with_name("slots.sqlite3")),
            ],
            input="Inspect the worktree.",
            text=True,
            capture_output=True,
            check=True,
        )
        events = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(events[-1]["kind"], "succeeded")
        worktree = self.pool / events[0]["attempt"]
        self.assertEqual(self.git(worktree, "rev-parse", "HEAD"), self.base)
