import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coordinator.build import Build, imports, live_changes, services
from coordinator.reviews import Reviews
from coordinator.store import Attempt, AttemptResult, BoardTask, Store

PYTHON = Path(sys.executable).as_posix()


class ImportTests(unittest.TestCase):
    def test_service_references_expose_only_literal_hosts(self):
        self.assertEqual(
            services(
                'fetch("https://api.example.com/private?token=hidden")\nhttps://user:password@db.example.org:443/test'
            ),
            {"service:api.example.com", "service:db.example.org"},
        )

    def test_python_imports_resolve_to_project_files(self):
        known = {"app/__init__.py", "app/store.py", "app/items.py", "src/tools.py"}
        text = (
            "import os\nfrom . import store\nfrom app.items import Item\nimport tools\n"
        )
        found = imports("app/search.py", text, known)
        self.assertEqual(
            found, {"app/__init__.py", "app/store.py", "app/items.py", "src/tools.py"}
        )

    def test_script_imports_resolve_relative_paths_only(self):
        known = {"ui/list.tsx", "api/store.ts", "api/index.js", "lib/util.mjs"}
        text = (
            'import React from "react";\n'
            'import { list } from "../ui/list";\n'
            "import { save } from './store.js';\n"
            'export * from "../lib/util.mjs";\n'
            'const api = require("../api");\n'
        )
        found = imports("api/search.ts", text, known)
        self.assertEqual(
            found, {"ui/list.tsx", "api/store.ts", "lib/util.mjs", "api/index.js"}
        )

    def test_a_file_that_does_not_parse_has_no_imports(self):
        self.assertEqual(imports("bad.py", "def (:\n", {"x.py"}), set())


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = self.root / "app"
        self.repository.mkdir()
        self.git(self.repository, "init")
        self.git(self.repository, "config", "user.name", "Test")
        self.git(self.repository, "config", "user.email", "test@example.invalid")
        self.git(self.repository, "config", "commit.gpgsign", "false")
        self.write(self.repository, "store.py", "items = []\n")
        self.write(self.repository, "search.py", "import store\n")
        self.write(self.repository, "page.py", "import search\n")
        self.write(self.repository, "notes.txt", "Not code.\n")
        self.git(self.repository, "add", ".")
        self.git(self.repository, "commit", "-m", "Start")
        self.starting = self.git(self.repository, "rev-parse", "HEAD")
        self.worktrees = {}
        for name in ("one", "two"):
            path = self.root / name
            self.git(
                self.repository, "worktree", "add", "--detach", str(path), self.starting
            )
            self.worktrees[name] = path

    def git(self, repository, *args):
        result = subprocess.run(  # nosec B603, B607: Test Git commands use fixed arguments.
            ["git", "-C", str(repository), *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def write(self, folder, name, text):
        (folder / name).write_text(text, encoding="utf-8")

    def attempt(self, key, name, status="running"):
        return Attempt(
            key,
            "t",
            "s",
            status,
            worktree=str(self.worktrees[name]),
            starting_commit=self.starting,
        )

    def test_live_changes_include_unsaved_and_new_files(self):
        worktree = self.worktrees["one"]
        self.write(worktree, "store.py", "items = []\nnames = []\n")
        self.write(worktree, "reminders.py", "import store\nwhen = 3\n")
        (worktree / "page.py").unlink()
        found = live_changes(worktree, self.starting)
        files = {file["path"]: file for file in found["files"]}
        self.assertEqual(files["store.py"]["status"], "changed")
        self.assertEqual(
            (files["store.py"]["added"], files["store.py"]["removed"]), (1, 0)
        )
        self.assertEqual(
            files["reminders.py"],
            {"path": "reminders.py", "status": "added", "added": 2, "removed": 0},
        )
        self.assertEqual(files["page.py"]["status"], "deleted")
        self.assertIn("+names = []", found["diff"])
        self.assertIn("+when = 3", found["diff"])

    def test_a_link_out_of_the_worktree_is_not_read(self):
        worktree = self.worktrees["one"]
        secret = self.root / "outside.txt"
        secret.write_text("private\n", encoding="utf-8")
        (worktree / "link.py").symlink_to(secret)
        found = live_changes(worktree, self.starting)
        self.assertNotIn("private", found["diff"])

    def test_the_map_marks_live_work_plans_and_overlaps(self):
        self.write(self.worktrees["one"], "store.py", "items = []\nnames = []\n")
        self.write(self.worktrees["one"], "reminders.py", "import store\n")
        self.write(self.worktrees["two"], "store.py", "items = ()\n")
        done = Attempt(
            "old",
            "t3",
            "s",
            "succeeded",
            result=AttemptResult("candidate", files=("added page.py",)),
        )
        tasks = (
            BoardTask(
                "t1", "Reminders", (), (), False, attempts=(self.attempt("a1", "one"),)
            ),
            BoardTask(
                "t2", "Store", (), (), False, attempts=(self.attempt("a2", "two"),)
            ),
            BoardTask("t3", "Page", (), (), True, attempts=(done,)),
            BoardTask(
                "t4",
                "Dates",
                (),
                (),
                False,
                goal="Add dates.py and use it in search.py.",
            ),
        )
        found = Build().describe(str(self.repository), "p" * 36, tasks)
        self.assertTrue(found["available"])
        self.assertEqual(found["label"], "the checkout")
        self.assertEqual(
            found["overlaps"], [{"path": "store.py", "attempts": ["a1", "a2"]}]
        )
        files = {file["path"]: file for file in found["map"]["files"]}
        self.assertEqual(files["reminders.py"]["state"], "new")
        self.assertEqual(files["reminders.py"]["uses"], ["store.py"])
        self.assertEqual(files["store.py"]["state"], "editing")
        self.assertEqual(files["search.py"]["planned"], ["t4"])
        self.assertEqual(files["dates.py"]["state"], "planned")
        self.assertEqual(files["page.py"]["uses"], ["search.py"])
        self.assertEqual(files["page.py"]["from"], ["t3"])
        self.assertEqual(found["map"]["unread"], 1)

        candidate = Build().describe(
            str(self.repository), "p" * 36, tasks, commit=self.starting
        )
        self.assertEqual(candidate["base"], self.starting)
        exact = {file["path"]: file for file in candidate["map"]["files"]}
        self.assertNotIn("reminders.py", exact)
        self.assertNotIn("dates.py", exact)
        self.assertEqual(exact["page.py"]["uses"], ["search.py"])
        self.assertEqual(candidate["overlaps"], found["overlaps"])

    def test_without_a_checkout_it_says_what_to_do(self):
        found = Build().describe("", "p", ())
        self.assertEqual(
            found,
            {"available": False, "why": "Set the project's local checkout first."},
        )

    def test_paused_files_and_service_hosts_appear_on_the_map(self):
        self.write(
            self.worktrees["one"],
            "search.py",
            'import store\nurl = "https://api.example.com/items"\n',
        )
        tasks = (
            BoardTask(
                "t",
                "Search",
                (),
                (),
                False,
                attempts=(self.attempt("a", "one", "paused"),),
            ),
        )
        found = Build().describe(str(self.repository), "p", tasks)
        by_path = {file["path"]: file for file in found["map"]["files"]}
        self.assertEqual(by_path["search.py"]["state"], "paused")
        self.assertIn("service:api.example.com", by_path["search.py"]["uses"])
        self.assertEqual(by_path["service:api.example.com"]["state"], "service")


class PreviewTests(unittest.TestCase):
    def test_a_live_preview_keeps_the_attempts_worktree(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        worktree = root / "work"
        worktree.mkdir()
        reviews = Reviews(Store(root / "pilot.sqlite3"))
        self.addCleanup(reviews.close)
        attempt = Attempt(
            "a1", "t", "s", "running", worktree=str(worktree), starting_commit="c"
        )
        command = f'"{PYTHON}" -c "print(\'Serving on http://127.0.0.1:8123\')"'
        reviews.preview("p", attempt, command)
        for _ in range(100):
            if not reviews.live("p")["a1"]["running"]:
                break
            time.sleep(0.05)
        self.assertEqual(reviews.live("p")["a1"]["url"], "http://127.0.0.1:8123")
        reviews.stop("p", "live:a1")
        self.assertEqual(reviews.live("p"), {})
        self.assertTrue(worktree.is_dir())


if __name__ == "__main__":
    unittest.main()
