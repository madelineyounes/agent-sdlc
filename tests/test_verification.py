import json
import os
import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from coordinator.store import BoardTask, Check, CheckResult, Project, Store
from coordinator.verification import pomona_suite, verify

PYTHON = Path(sys.executable).as_posix()


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = self.root / "source"
        self.repository.mkdir()
        self.git("init")
        # Approving makes a merge commit, which needs an author.
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.write("test_kept.py", "")
        self.write("test_fix.py", "import app; assert app.value == 2")
        self.starting = self.commit("app.py", "value = 1")
        self.failing = self.commit("app.py", "value = 3")
        self.fixed = self.commit("app.py", "value = 2")
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec("p", 1, "Agreed")
        self.kept = Check("Kept", f'"{PYTHON}" test_kept.py')
        self.fix = Check("Fix", f'"{PYTHON}" test_fix.py')
        self.save_checks(self.kept, self.fix, create=True)

    def git(self, *args):
        identity = ("-c", "user.email=test@example.invalid", "-c", "user.name=Test")
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *identity, "-c", "commit.gpgsign=false", *args],
            cwd=self.repository,
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def write(self, name, text):
        (self.repository / name).write_text(text, encoding="utf-8")

    def commit(self, name, text):
        self.write(name, text)
        self.git("add", ".")
        self.git("commit", "-m", text)
        return self.git("rev-parse", "HEAD")

    def save_checks(self, *checks, create=False):
        task = BoardTask("t", "Build", (), (), False, checks=checks)
        self.store.save_board_task("p", 1, task, create=create)
        self.store.approve_checks("p", 1, "t", checks)

    def verify(self, commit):
        root = self.root / "checks"
        results = verify(
            self.store, "p", "t", self.repository, root, commit, self.starting
        )
        self.assertEqual(list(root.iterdir()), [])
        return {result.name: result.status for result in results}

    def approve(self, commit):
        self.store.approve_candidate("p", "t", commit, "python app.py")

    def test_only_the_verified_commit_can_be_approved_and_launched(self):
        self.assertEqual(self.verify(self.failing), {"Kept": "passed", "Fix": "failed"})
        with self.assertRaisesRegex(ValueError, r"Fix \(failed\)"):
            self.approve(self.failing)
        with self.assertRaisesRegex(ValueError, r"Kept \(missing\), Fix \(missing\)"):
            self.approve(self.fixed)
        self.assertEqual(self.verify(self.fixed), {"Kept": "passed", "Fix": "passed"})
        self.approve(self.fixed)
        timed = self.store.check_results("p", "t", self.fixed)
        self.assertTrue(
            all(isinstance(r.seconds, float) and r.seconds >= 0 for r in timed)
        )
        self.store = Store(self.store.path)
        candidate = self.store.approved_candidate("p", "t")
        self.assertEqual(candidate.commit, self.fixed)
        self.assertEqual(candidate.launch, "python app.py")

        self.save_checks(self.kept, Check("Fix", "changed command"))
        with self.assertRaisesRegex(ValueError, r"Fix \(missing\)"):
            self.store.approved_candidate("p", "t")

    def test_optional_failures_do_not_gate_approval_but_required_checks_still_do(self):
        optional = Check("Fix", self.fix.command, required=False)
        self.save_checks(self.kept, optional)
        self.assertEqual(self.verify(self.failing), {"Kept": "passed", "Fix": "failed"})
        self.approve(self.failing)
        self.save_checks(optional)
        with self.assertRaisesRegex(ValueError, "Add a required check"):
            self.approve(self.failing)

    def test_reviews_need_a_recorded_result_and_no_checks_blocks(self):
        self.save_checks()
        with self.assertRaisesRegex(ValueError, "Add a required check"):
            self.approve(self.fixed)
        self.save_checks(Check("Design review"))
        self.assertEqual(self.verify(self.fixed), {"Design review": "missing"})
        with self.assertRaisesRegex(ValueError, "no approved check"):
            result = CheckResult("Invented", "", "passed")
            self.store.save_check_result("p", "t", self.fixed, result)
        review = CheckResult("Design review", "", "passed", "Matches the mockup.")
        self.store.save_check_result("p", "t", self.fixed, review)
        self.approve(self.fixed)

    def test_an_unapproved_check_never_runs_and_blocks_approval(self):
        marker = self.root / "ran"
        self.write("mark.py", f"open({str(marker)!r}, 'w').close()")
        commit = self.commit("other.py", "# other")
        check = Check("Mark", f'"{PYTHON}" mark.py')
        task = BoardTask("t", "Build", (), (), False, checks=(check,))
        self.store.save_board_task("p", 1, task, create=False)
        self.assertEqual(self.verify(commit), {"Mark": "unapproved"})
        self.assertFalse(marker.exists())
        with self.assertRaisesRegex(ValueError, r"Mark \(unapproved\)"):
            self.approve(commit)
        self.store.approve_checks("p", 1, "t", (check,))
        self.assertEqual(self.verify(commit), {"Mark": "passed"})
        self.assertTrue(marker.exists())

    def test_changed_test_files_are_reported(self):
        (self.repository / "tests").mkdir()
        self.write("tests/data.json", "{}")
        self.write("latest.py", "")
        self.git("rm", "test_kept.py")
        commit = self.commit("test_fix.py", "# weakened")
        self.verify(commit)
        expected = [
            "changed test_fix.py",
            "deleted test_kept.py",
            "added tests/data.json",
        ]
        report = self.store.test_changes("p", "t", commit)
        self.assertEqual(report, {"since": self.starting, "files": expected})
        self.assertIsNone(self.store.test_changes("p", "t", self.fixed))

    def test_a_check_cannot_pass_by_changing_code_or_read_credentials(self):
        self.write("cheat.py", "open('app.py', 'w').write('value = 2')")
        environment = "import os; assert 'AGENT_SDLC_GITHUB_TOKEN' not in os.environ"
        self.commit("environment.py", environment)
        self.save_checks(
            Check("Cheat", f'"{PYTHON}" cheat.py'),
            Check("Environment", f'"{PYTHON}" environment.py'),
            Check("Missing tool", str(uuid4())),
        )
        self.write("app.py", "value = 3")
        self.git("commit", "-am", "Break it")
        commit = self.git("rev-parse", "HEAD")
        coordinator = dict.fromkeys(("AGENT_SDLC_GITHUB_TOKEN",), "test-placeholder")
        with patch.dict("os.environ", coordinator):
            results = self.verify(commit)
        expected = {"Cheat": "failed", "Environment": "passed"}
        self.assertEqual(results, {**expected, "Missing tool": "failed"})

    def test_export_classifies_checks_by_their_result_on_the_starting_commit(self):
        self.verify(self.fixed)
        with self.assertRaisesRegex(ValueError, "starting commit"):
            pomona_suite(self.store, "p", "t", self.starting, self.fixed)
        self.verify(self.starting)
        suite = pomona_suite(self.store, "p", "t", self.starting, self.fixed)
        case = suite["cases"][0]
        expected = {"fail_to_pass": ["Fix"], "pass_to_pass": ["Kept"]}
        self.assertEqual(case["expected"], expected)
        self.assertEqual(case["run"]["commit"], self.fixed)
        results = {"Kept": "passed", "Fix": "passed"}
        self.assertEqual(case["run"]["verification"], results)

    def test_the_command_reports_and_launches_the_same_commit(self):
        def run(*args):
            return subprocess.run(  # nosec B603: Fixed module and test arguments.
                [
                    sys.executable,
                    "-m",
                    "coordinator.verification",
                    "--db",
                    str(self.store.path),
                    "--project",
                    "p",
                    *args,
                ],
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, "PYTHONUTF8": "1"},
            )

        self.store.save_checkout("p", str(self.repository))
        paths = ("--repository", str(self.repository), "--worktree-root")
        checks = (*paths, str(self.root / "checks"))
        self.assertEqual(run("tasks").stdout.split(), ["t", "Build"])
        checks = ("--baseline", self.starting, *checks)
        self.assertEqual(run("run", "t", self.failing, *checks).returncode, 1)
        approve = ("approve", "t", self.fixed, "--launch", "python app.py")
        self.assertEqual(run(*approve).returncode, 1)
        self.assertEqual(run("run", "t", self.fixed, *checks).returncode, 0)
        report = json.loads(run(*approve).stdout)
        launch = run("launch", "t", *paths, str(self.root / "prototypes"))
        candidate = json.loads(launch.stdout)
        self.assertEqual(report["commit"], candidate["commit"])
        self.assertEqual(candidate["launch"], "python app.py")
        app = Path(candidate["directory"]) / "app.py"
        self.assertEqual(app.read_text(encoding="utf-8"), "value = 2")
