import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from coordinator.store import MIGRATIONS, Attempt, Decision, Project, Store, Task


class StoreTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "pilot.sqlite3"
        self.store = Store(self.path)
        self.project = Project("browser-project", "Notes", "https://example.org/repo")
        self.store.save_project(self.project)

    def test_project_budget_counts_all_reported_attempts(self):
        project = self.project.id
        self.store.save_budget(project, 10, 75, "pause")
        self.store.add_task(project, "one", "One")
        for key, cost in (("a", 5), ("b", 2.5)):
            self.store.save_attempt(project, Attempt(key, "one", key, "failed"))
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE attempts SET dollars = ? WHERE id = ?", (cost, key))
        self.assertTrue(Store(self.path).budget(project)["reached"])
        self.store.save_budget(project, 10, 80, "warn")
        self.assertFalse(self.store.budget(project)["reached"])
        with self.assertRaises(ValueError):
            self.store.save_budget(project, 10, 101, "warn")

    def test_restart_recovers_projects_tasks_approvals_and_native_sessions(self):
        project = self.project.id
        self.store.add_decision(project, "design", "rev-1", "Approve the design?")
        self.store.add_task(project, "task", "Build", decisions=("design",))
        self.store.approve(project, "design", "Matches the spec")
        self.store.add_task(project, "other", "Check")
        running = Attempt("first", "task", "native-1", "running")
        other = Attempt("second", "other", "native-2", "running")
        self.store.save_attempt(project, running)
        self.store.save_attempt(project, other)
        paused = Attempt("first", "task", "native-1", "waiting")
        self.store.save_attempt(project, paused)

        recovered = Store(self.path).load_project(project)
        self.assertEqual(recovered.project, self.project)
        tasks = (Task("other", "Check", False), Task("task", "Build", False))
        self.assertEqual(recovered.tasks, tasks)
        decision = Decision(
            "design", "rev-1", "Approve the design?", "Matches the spec"
        )
        self.assertEqual(recovered.decisions, (decision,))
        self.assertEqual(recovered.attempts, (paused, other))

    def test_approving_releases_only_tasks_without_remaining_blockers(self):
        project = self.project.id
        self.store.add_decision(project, "design", "rev-1", "Approve the design?")
        self.store.add_task(project, "prerequisite", "Prepare")
        self.store.add_task(
            project,
            "gated",
            "Build",
            prerequisites=("prerequisite",),
            decisions=("design",),
        )
        self.store.add_task(project, "released", "Review", decisions=("design",))
        self.assertEqual(
            self.store.blockers(project, "gated"),
            (("decision", "design"), ("task", "prerequisite")),
        )
        released = self.store.approve(project, "design", "Approved")
        self.assertEqual(released, ("released",))
        blockers = self.store.blockers(project, "gated")
        self.assertEqual(blockers, (("task", "prerequisite"),))
        self.store.complete_task(project, "prerequisite")
        self.assertEqual(Store(self.path).blockers(project, "gated"), ())

    def test_an_invalid_cross_project_edge_rolls_back_task_creation(self):
        other = Project("second-project", self.project.name)
        self.store.save_project(other)
        self.store.add_task(other.id, "foreign-task", "Other project")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add_task(
                self.project.id, "task", "Build", prerequisites=("foreign-task",)
            )
        self.assertEqual(self.store.load_project(self.project.id).tasks, ())
        other_tasks = self.store.load_project(other.id).tasks
        self.assertEqual(other_tasks, (Task("foreign-task", "Other project", False),))

    def version(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    def test_an_unversioned_database_is_adopted_and_upgraded_once(self):
        self.path = self.path.with_name("unversioned.sqlite3")
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(MIGRATIONS[0])
            db.execute("INSERT INTO projects VALUES ('browser-project', 'Notes', '')")
            db.execute(
                "INSERT INTO tasks VALUES ('browser-project', 'task', 'Build', 0)"
            )
            db.commit()
        self.assertEqual(self.version(), 0)
        added = "ALTER TABLE projects ADD COLUMN added TEXT"
        with patch("coordinator.store.MIGRATIONS", (*MIGRATIONS, added)):
            for _ in range(2):
                store = Store(self.path)
                self.assertEqual(self.version(), len(MIGRATIONS) + 1)
                tasks = store.load_project(self.project.id).tasks
                self.assertEqual(tasks, (Task("task", "Build", False),))
        with self.assertRaisesRegex(ValueError, "Update Arachne"):
            Store(self.path)

    def test_a_failed_migration_leaves_the_database_unchanged(self):
        broken = "ALTER TABLE projects ADD COLUMN added TEXT; SELECT missing"
        with (
            patch("coordinator.store.MIGRATIONS", (*MIGRATIONS, broken)),
            self.assertRaises(sqlite3.OperationalError),
        ):
            Store(self.path)
        self.assertEqual(self.version(), len(MIGRATIONS))
        self.assertEqual(Store(self.path).load_project(self.project.id).tasks, ())
        with closing(sqlite3.connect(self.path)) as db:
            columns = [row[1] for row in db.execute("PRAGMA table_info(projects)")]
        self.assertNotIn("added", columns)
