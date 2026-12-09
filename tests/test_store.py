import sqlite3
import tempfile
import unittest
from pathlib import Path

from coordinator.store import Attempt, Decision, Project, Store, Task


class StoreTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "pilot.sqlite3"
        self.store = Store(self.path)
        self.project = Project("browser-project", "Notes", "https://example.org/repo")
        self.store.save_project(self.project)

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
