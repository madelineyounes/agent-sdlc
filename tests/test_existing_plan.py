import tempfile
import unittest
from base64 import b64encode
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from coordinator.existing_plan import (
    add_tasks,
    add_to_draft,
    planning_files,
    read_plan,
    repository_name,
)
from coordinator.store import Project, Store

ROADMAP = "# Delivery roadmap\n\nShip the list first."
LIST_BODY = "Show each item.\n\n- [x] Sketch it\n- [ ] Items can be listed\n"


def issue(number, title, body="", **extra):
    return {"number": number, "title": title, "body": body, "labels": [], **extra}


ISSUES = [
    issue(1, "Item list", LIST_BODY, labels=[{"name": "ui"}, {"name": "UI"}]),
    issue(2, "Reminders", "Blocked by #1 and #3", milestone={"title": "First"}),
    issue(3, "Expiry dates", "Depends on #2"),
    issue(4, "Draft change", pull_request={}, draft=True),
]


def fake_github(path):
    """Answer like the GitHub API for one small repository."""
    base = "/repos/example/pantry"
    if path == base:
        return {
            "full_name": "example/pantry",
            "default_branch": "main",
            "description": "Track food.",
            "size": 10,
        }
    if path.startswith(f"{base}/issues"):
        return ISSUES
    if path.startswith(f"{base}/milestones"):
        counts = {"open_issues": 1, "closed_issues": 2}
        return [{"title": "First", "state": "open", **counts}]
    if path.startswith(f"{base}/git/trees/main"):
        names = ("src/app.py", "docs/roadmap.md", "README.md")
        tree = [{"type": "blob", "path": name, "sha": name} for name in names]
        return {"tree": tree, "truncated": False}
    if path.startswith(f"{base}/git/blobs/"):
        return {"content": b64encode(ROADMAP.encode()).decode()}
    raise AssertionError(f"Unexpected request: {path}")


class ExistingPlanTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(folder / "pilot.sqlite3")
        url = "https://github.com/example/pantry"
        self.project = Project(str(uuid4()), "Pantry", url)
        self.store.create_project(self.project)
        with patch("coordinator.existing_plan.read_github", fake_github):
            self.plan = read_plan("example/pantry")
        self.store.save_github_plan(self.project.id, self.plan)

    def draft(self, revision=None, paths=(), numbers=()):
        found = list(paths), list(numbers)
        return add_to_draft(self.store, self.project, revision, *found)

    def approve(self, *numbers):
        self.draft(None, (), numbers)
        self.store.approve_spec(self.project.id, 1, "Agreed")

    def test_repository_addresses(self):
        for value in (
            "example/pantry",
            "https://github.com/example/pantry",
            "https://github.com/example/pantry.git",
            "https://github.com/example/pantry/issues/3",
        ):
            self.assertEqual(repository_name(value), "example/pantry")
        for value in ("http://github.com/a/b", "https://example.org/a/b", "a", "../b"):
            with self.subTest(value), self.assertRaises(ValueError):
                repository_name(value)

    def test_only_planning_markdown_is_read_and_secrets_never_are(self):
        names = [
            *("docs/guide.md", "docs/roadmap.md", "README.md", "notes.md"),
            *("node_modules/x/README.md", ".github/plan.md", "docs/plan.txt"),
            *("secrets/plan.md", "docs/.env.md"),
        ]
        files = [{"type": "blob", "path": name} for name in names]
        files.append({"type": "blob", "path": "docs/spec.md", "size": 10_000_000})
        found = [item["path"] for item in planning_files(files)]
        self.assertEqual(found, ["README.md", "docs/roadmap.md", "docs/guide.md"])

    def test_a_plan_separates_issues_from_pull_requests(self):
        plan = self.plan
        paths = [item["path"] for item in plan["documents"]]
        self.assertEqual(paths, ["README.md", "docs/roadmap.md"])
        self.assertEqual(plan["documents"][0]["title"], "Delivery roadmap")
        self.assertEqual([item["number"] for item in plan["issues"]], [1, 2, 3])
        self.assertEqual([item["number"] for item in plan["pulls"]], [4])
        self.assertEqual(
            (plan["issues"][0]["done"], plan["issues"][0]["steps"]), (1, 2)
        )
        self.assertEqual(plan["issues"][1]["milestone"], "First")
        self.assertEqual((plan["more_documents"], plan["more_issues"]), (0, False))

    def test_an_unreadable_answer_is_reported(self):
        with (
            patch("coordinator.existing_plan.read_github", return_value={}),
            self.assertRaisesRegex(ValueError, "could not read"),
        ):
            read_plan("example/pantry")

    def test_chosen_work_joins_the_draft_once_and_keeps_what_was_written(self):
        first = self.store.save_spec(self.project, None, "Mine.", "I wrote this.", ())
        self.assertEqual(first.latest.number, 1)
        state = self.draft(1, ["docs/roadmap.md"], [1, 2])
        text = state.latest.criteria
        self.assertEqual(state.latest.journey, "Mine.")
        for part in ("I wrote this.", "Items can be listed (#1)", "Reminders (#2)"):
            self.assertIn(part, text)
        self.assertNotIn("Sketch it", text)
        self.assertEqual(len(state.latest.sources), 3)
        again = self.draft(state.latest.number, ["docs/roadmap.md"], [1, 2])
        self.assertEqual(again.latest.criteria, text)
        self.assertEqual(len(again.latest.sources), 3)
        _, saved = self.store.open_project(self.project.id)
        self.assertEqual(len(saved["brainstorm"].content["sources"]), 3)

    def test_choices_must_come_from_the_plan(self):
        for paths, numbers in (([], []), (["docs/other.md"], []), ([], [4])):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.draft(None, paths, numbers)

    def test_issues_become_linked_tasks_that_wait_for_their_blockers(self):
        self.approve(1, 2, 3)
        tasks = add_tasks(self.store, self.project.id, 1, [1, 2, 3])
        found = {task.title: task for task in tasks}
        first, second = found["Item list"], found["Reminders"]
        third = found["Expiry dates"]
        self.assertEqual(first.goal, "Show each item.")
        self.assertEqual(len(first.tags), 1)
        self.assertEqual(first.criteria, ("AC-1",))
        self.assertEqual(first.github_links[0].url, f"{self.plan['url']}/issues/1")
        self.assertEqual(set(second.prerequisites), {first.id, third.id})
        # Issue 3 also waits for issue 2, which a board cannot hold.
        self.assertEqual(third.prerequisites, ())
        again = add_tasks(self.store, self.project.id, 1, [1, 2, 3])
        self.assertEqual(len(again), 3)


if __name__ == "__main__":
    unittest.main()
