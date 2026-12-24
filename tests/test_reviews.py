import subprocess  # nosec B404: Tests use a disposable Git repository.
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coordinator.attempts import Attempts
from coordinator.needs import needs_you
from coordinator.reviews import Reviews
from coordinator.runners import ScriptedRunner, ScriptedSession
from coordinator.store import BoardTask, Check, CheckResult, Project, Store

PYTHON = Path(sys.executable).as_posix()


class WritingSession(ScriptedSession):
    def events(self):
        fixed = "Changes the builder asked for" in self.brief
        path = self.directory / ("app.py" if fixed else "draft.py")
        path.write_text(f"value = {2 if fixed else 1}\n", encoding="utf-8")
        yield from super().events()


class WritingRunner(ScriptedRunner):
    """Leave a draft first, then the corrected file once changes are asked for."""

    def start(self, request, resume=None):
        made = super().start(request, resume)
        session = WritingSession(made.attempt, made.session)
        session.brief, session.directory = request.brief, request.directory()
        self.brief = request.brief
        return session


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = self.root / "app"
        self.repository.mkdir()
        self.git("init")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("commit", "--allow-empty", "-m", "Start")
        self.starting = self.git("rev-parse", "HEAD")
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec("p", 1, "Agreed")
        command = f'"{PYTHON}" -c "import app; print(\'value\', app.value)"'
        self.checks = (Check("Unit", command), Check("Look"))
        task = BoardTask("t", "Build", (), (), False, checks=self.checks)
        self.store.save_board_task("p", 1, task, create=True)
        self.store.approve_checks("p", 1, "t", self.checks)
        self.store.save_checkout("p", str(self.repository))
        self.runner = WritingRunner()
        self.attempts = Attempts(self.store, {"writing": self.runner})
        self.reviews = Reviews(self.store)
        self.addCleanup(self.reviews.close)
        self.addCleanup(self.attempts.close)
        self.attempts.start("p", 1, "t", "writing")
        self.first = self.candidate(1)

    def git(self, *args):
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *args],
            cwd=self.repository,
            check=True,
            text=True,
            capture_output=True,
        )
        return result.stdout.strip()

    def until(self, ready):
        for _ in range(400):
            found = ready()
            if found:
                return found
            time.sleep(0.05)
        return self.fail("Nothing changed in time.")

    def tasks(self):
        return self.store.board_tasks("p", 1)

    def candidate(self, attempts):
        def ready():
            made = self.tasks()[0].attempts
            done = len(made) == attempts and made[0].result
            return done and made[0].result.commit

        return self.until(ready)

    def review(self):
        return self.reviews.describe("p", self.tasks())["t"]

    def check(self, commit):
        self.reviews.check("p", 1, "t", commit)
        return self.until(lambda: (r := self.review()) and not r["busy"] and r)

    def needs(self):
        spec, tasks = self.store.get_spec("p"), self.tasks()
        return needs_you(spec, tasks, self.reviews.describe("p", tasks))

    def test_a_failed_candidate_is_sent_back_and_its_correction_is_approved(self):
        review = self.check(self.first)
        self.assertEqual([c["status"] for c in review["checks"]], ["failed", "missing"])
        self.assertEqual(self.needs()[0]["detail"], "Failed: Unit")
        with self.assertRaisesRegex(ValueError, "Unit"):
            self.reviews.approve("p", 1, "t", self.first, "python app.py")

        attempt = self.tasks()[0].attempts[0].id
        self.attempts.request_changes("p", 1, attempt, "writing", "Add the app.")
        fixed = self.candidate(2)
        for part in ("Add the app.", "Unit failed", "No module named"):
            self.assertIn(part, self.runner.brief)
        self.assertEqual(self.git("rev-parse", f"{fixed}^"), self.first)
        with self.assertRaisesRegex(ValueError, "latest candidate"):
            self.attempts.request_changes("p", 1, attempt, "writing", "Again.")

        review = self.check(fixed)
        self.assertEqual([c["status"] for c in review["checks"]], ["passed", "missing"])
        self.assertEqual(review["earlier_checks"][attempt][0]["status"], "failed")
        # The review covers everything since the work began, not only the correction.
        self.assertEqual(review["starting"], self.starting)
        self.assertEqual(set(review["files"]), {"added app.py", "added draft.py"})
        self.assertIn("draft.py", self.reviews.diff("p", 1, "t", fixed)["diff"])
        seen = CheckResult("Look", "", "passed", "It reads well.")
        self.reviews.record("p", 1, "t", fixed, seen)
        self.assertIn("before it merges", self.needs()[0]["title"])

        self.reviews.approve("p", 1, "t", fixed, "python app.py")
        # The task list is read before the busy flag, so wait for the outcome itself.
        review = self.until(
            lambda: (
                (r := self.review())
                and not r["busy"]
                and (r["approved"] or r["error"])
                and r
            )
        )
        self.assertEqual((review["error"], review["approved"]), ("", True))
        self.assertEqual(review["launch"], "python app.py")
        self.assertEqual(self.tasks()[0].state, "Done")
        self.assertEqual(self.needs(), [])
        self.git("merge-base", "--is-ancestor", fixed, "arachne/integration-p")

    def test_only_the_commit_on_screen_can_be_acted_on(self):
        for act in (self.reviews.check, self.reviews.diff):
            with self.assertRaisesRegex(ValueError, "Reload the board"):
                act("p", 1, "t", self.starting)
        with self.assertRaisesRegex(ValueError, "Reload the board"):
            self.reviews.open("p", 1, "t", self.starting, "python app.py")

    def test_pomona_report_must_match_the_commit_and_cannot_approve_it(self):
        with self.assertRaisesRegex(ValueError, "version 1 report"):
            self.reviews.import_pomona("p", 1, "t", self.first, [])
        report = {
            "schema_version": 1,
            "cases": [
                {
                    "id": "t",
                    "run": {"commit": self.starting},
                    "metrics": {"quality": {"status": "pass", "score": 0.9}},
                }
            ],
        }
        with self.assertRaisesRegex(ValueError, "exact commit"):
            self.reviews.import_pomona("p", 1, "t", self.first, report)
        report["cases"][0]["run"]["commit"] = self.first
        self.reviews.import_pomona("p", 1, "t", self.first, report)
        self.assertEqual(
            self.review()["pomona"],
            {"metrics": [{"name": "quality", "score": 0.9, "status": "pass"}]},
        )
        with self.assertRaisesRegex(ValueError, "Required checks"):
            self.reviews.approve("p", 1, "t", self.first, "python app.py")

    def test_a_prototype_opens_from_its_commit_and_stops(self):
        for launch, error in (("", "Enter the command"), ("'", "could not be read")):
            with self.assertRaisesRegex(ValueError, error):
                self.reviews.open("p", 1, "t", self.first, launch)
        with self.assertRaisesRegex(ValueError, "did not start"):
            self.reviews.open("p", 1, "t", self.first, "no-such-program-here")
        code = "import draft, time; print('http://0.0.0.0:9/a'); time.sleep(60)"
        self.reviews.open("p", 1, "t", self.first, f'"{PYTHON}" -c "{code}"')
        shown = self.until(
            lambda: (p := self.review()["prototype"]) and (p["url"] or p["exit"]) and p
        )
        self.assertEqual((shown["running"], shown["commit"]), (True, self.first))
        self.assertEqual(shown["url"], "http://localhost:9/a")
        self.assertTrue(Path(shown["directory"], "draft.py").exists())
        self.reviews.stop("p", "t")
        self.assertIsNone(self.review()["prototype"])
        self.assertFalse(Path(shown["directory"]).exists())


if __name__ == "__main__":
    unittest.main()
