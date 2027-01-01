import json
import subprocess  # nosec B404: Tests use a disposable Git repository.
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from coordinator.attempts import Attempts, find_checkout
from coordinator.runners import RunnerEvent, RunnerInfo, ScriptedRunner, ScriptedSession
from coordinator.server import create_server
from coordinator.store import (
    Attempt,
    BoardTask,
    Check,
    CheckResult,
    Project,
    Question,
    Store,
)

QUESTION = Question("UTC or local time?", "Use a calendar date.", ("UTC", "Local"))


class HoldingSession(ScriptedSession):
    """Keep working until stopped, like a slow agent."""

    def events(self):
        yield RunnerEvent("started", self.attempt, self.session)
        yield RunnerEvent("progress", self.attempt, self.session, "Working")
        while not self.stopped:
            time.sleep(0.02)
        yield RunnerEvent("stopped", self.attempt, self.session)


class HoldingRunner(ScriptedRunner):
    def __init__(self, stop=True):
        super().__init__()
        self.briefs, self.resumed, self.can_stop = [], [], stop

    def describe(self):
        return RunnerInfo(
            "Holding", "1", available=True, resume=True, stop=self.can_stop
        )

    def start(self, request, resume=None):
        self.briefs.append(request.brief)
        self.resumed.append(resume)
        return HoldingSession(request.attempt, resume or str(uuid4()))


def git(directory, *args):
    identity = ("-c", "user.email=test@example.invalid", "-c", "user.name=Test")
    return subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
        ["git", *identity, "-c", "commit.gpgsign=false", *args],
        cwd=directory,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()


class PauseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        repository = self.root / "app"
        repository.mkdir()
        git(repository, "init")
        git(repository, "commit", "--allow-empty", "-m", "Start")
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        self.store.approve_spec("p", 1, "Agreed")
        task = BoardTask("first", "First", (), (), False, criteria=("AC-1",))
        self.store.save_board_task("p", 1, task, create=True)
        self.store.save_checkout("p", find_checkout(str(repository)))
        self.holding, self.stuck = HoldingRunner(), HoldingRunner(stop=False)
        self.attempts = Attempts(
            self.store, {"holding": self.holding, "stuck": self.stuck}
        )
        self.addCleanup(self.attempts.close)

    def latest(self):
        return self.store.board_tasks("p", 1)[0].attempts

    def running(self):
        for _ in range(200):
            attempts = self.latest()
            if (
                attempts[0].status == "running"
                and attempts[0].id in self.attempts.sessions
            ):
                return attempts[0]
            time.sleep(0.02)
        self.fail("The attempt did not start.")

    def test_a_budget_pause_stops_running_work_without_discarding_it(self):
        self.attempts.start("p", 1, "first", "holding")
        first = self.running()
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE attempts SET dollars = 1 WHERE id = ?", (first.id,))
        self.store.save_budget("p", 2, 50, "pause")
        self.attempts.pause_budget("p")
        self.assertEqual(self.latest()[0].status, "paused")
        with self.assertRaisesRegex(ValueError, "spending is paused"):
            self.attempts.resume("p", 1, first.id, "")
        self.store.save_budget("p", 4, 50, "pause")
        self.attempts.resume("p", 1, first.id, "")
        self.assertEqual(self.running().worktree, first.worktree)

    def test_a_paused_attempt_keeps_its_worktree_and_resumes_where_it_was(self):
        self.attempts.start("p", 1, "first", "holding")
        first = self.running()
        self.attempts.pause("p", 1, first.id)
        paused = self.latest()[0]
        self.assertEqual(paused.status, "paused")
        self.assertIn(("paused", "Paused by you."), [e[:2] for e in paused.events])
        self.assertEqual(self.store.board_tasks("p", 1)[0].state, "Waiting")
        self.assertEqual(len(self.latest()), 1, "A pause is not retried.")
        with self.assertRaisesRegex(ValueError, "Only a running attempt"):
            self.attempts.pause("p", 1, first.id)
        self.attempts.resume("p", 1, first.id, "")
        second = self.running()
        self.assertEqual(
            (second.continues, second.worktree), (first.id, first.worktree)
        )
        self.assertEqual(self.holding.resumed[-1], first.session_id)
        self.assertIn("The builder paused you, then resumed.", self.holding.briefs[-1])
        self.assertIn(("resumed", "Resumed."), [e[:2] for e in second.events])
        with self.assertRaisesRegex(ValueError, "latest paused attempt"):
            self.attempts.resume("p", 1, first.id, "")

    def test_guidance_is_recorded_and_reaches_the_agent(self):
        self.attempts.start("p", 1, "first", "holding")
        first = self.running()
        self.attempts.guide("p", 1, first.id, "Use the dates module.")
        second = self.running()
        old = next(a for a in self.latest() if a.id == first.id)
        kinds = [e[:2] for e in old.events]
        self.assertIn(("guidance", "Use the dates module."), kinds)
        self.assertIn(("paused", "Paused to pass on your guidance."), kinds)
        self.assertIn(
            "The builder's guidance:\nUse the dates module.", self.holding.briefs[-1]
        )
        resumed = ("resumed", "Resumed with your guidance: Use the dates module.")
        self.assertIn(resumed, [e[:2] for e in second.events])
        self.attempts.pause("p", 1, second.id)
        with self.assertRaisesRegex(ValueError, "latest running or paused"):
            self.attempts.guide("p", 1, first.id, "Too late.")

    def test_a_runner_that_cannot_stop_safely_is_not_paused(self):
        self.attempts.start("p", 1, "first", "stuck")
        attempt = self.running()
        with self.assertRaisesRegex(ValueError, "Holding can't be paused"):
            self.attempts.pause("p", 1, attempt.id)
        self.assertEqual(self.latest()[0].status, "running")
        with self.assertRaisesRegex(ValueError, "Holding can't be stopped"):
            self.attempts.stop("p", 1, attempt.id)
        self.attempts.sessions[attempt.id][1].stop()

    def test_stop_now_ends_the_session_without_retry_or_resume(self):
        self.attempts.start("p", 1, "first", "holding")
        first = self.running()
        self.attempts.stop("p", 1, first.id)
        self.assertEqual(self.latest()[0].status, "stopped")
        self.assertNotIn(first.id, self.attempts.sessions)
        self.assertEqual(len(self.latest()), 1)
        self.assertEqual(self.latest()[0].worktree, first.worktree)
        self.assertIn(
            ("stopped", "Stopped by you."), [e[:2] for e in self.latest()[0].events]
        )

    def test_failed_stop_does_not_claim_the_session_ended(self):
        self.attempts.start("p", 1, "first", "holding")
        attempt = self.running()
        session = self.attempts.sessions[attempt.id][1]
        with (
            patch.object(session, "stop", side_effect=OSError("Unable to stop")),
            self.assertRaisesRegex(OSError, "Unable to stop"),
        ):
            self.attempts.stop("p", 1, attempt.id)
        self.assertEqual(self.latest()[0].status, "running")
        self.attempts.stop("p", 1, attempt.id)


class CommentTests(unittest.TestCase):
    def test_comments_sit_on_part_of_a_question_and_can_be_resolved(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        store = Store(folder / "pilot.sqlite3")
        store.save_spec(Project("p", "Notes"), None, "Open.", "It opens.", ())
        store.approve_spec("p", 1, "Agreed")
        store.save_board_task("p", 1, BoardTask("t", "T", (), (), False), create=True)
        store.create_attempt("p", 1, Attempt("a", "t", "", "queued"), 1)
        store.record_event("p", RunnerEvent("needs_input", "a", "s", question=QUESTION))
        store.add_comment("p", "a", "Local", "Packs show local dates.")
        with self.assertRaisesRegex(ValueError, "what the comment is about"):
            store.add_comment("p", "a", "Something else", "No.")
        with self.assertRaisesRegex(ValueError, "agent's question"):
            store.add_comment("p", "missing", "question", "No.")
        [comment] = store.board_tasks("p", 1)[0].attempts[0].comments
        self.assertEqual(
            (comment.anchor, comment.text, comment.resolved),
            ("Local", "Packs show local dates.", False),
        )
        store.resolve_comment("p", comment.id, True)
        self.assertTrue(store.board_tasks("p", 1)[0].attempts[0].comments[0].resolved)
        with self.assertRaisesRegex(ValueError, "gone"):
            store.resolve_comment("p", "nope", True)


PROJECT = "a6eec855-d52d-4359-a2b0-6b0871b0bbe2"


class MoveTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        store = Store(folder / "pilot.sqlite3")
        store.save_spec(Project(PROJECT, "Notes"), None, "Open.", "It opens.", ())
        store.approve_spec(PROJECT, 1, "Agreed")
        self.ids = {name: str(uuid4()) for name in ("first", "second")}
        check = Check("Unit", "true")
        store.save_board_task(
            PROJECT,
            1,
            BoardTask(self.ids["first"], "First", (), (), False, checks=(check,)),
            create=True,
        )
        store.save_board_task(
            PROJECT,
            1,
            BoardTask(self.ids["second"], "Second", (), (self.ids["first"],), False),
            create=True,
        )
        self.store = store
        server = self.enterContext(create_server(folder / "pilot.sqlite3", port=0))
        worker = Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.client = self.enterContext(
            closing(HTTPConnection("127.0.0.1", server.server_port))
        )

    def move(self, name, to):
        body = {
            "action": "move",
            "project": PROJECT,
            "revision": 1,
            "id": self.ids[name],
            "to": to,
            "runner": "scripted",
        }
        self.client.request(
            "POST",
            "/api/attempts",
            json.dumps(body),
            {"Content-Type": "application/json"},
        )
        response = self.client.getresponse()
        return response.status, json.load(response)

    def test_a_card_moves_only_where_the_coordinator_allows_and_says_why_not(self):
        cases = (
            (
                "second",
                "In progress",
                "can't start until the work it waits for is approved",
            ),
            ("first", "Done", "Done needs an approved commit"),
            ("first", "Waiting", "Only running work"),
            ("first", "In review", "when an agent finishes"),
            ("second", "Ready", "once nothing blocks them"),
            ("first", "Elsewhere", "Choose a column"),
        )
        for name, to, words in cases:
            with self.subTest(to=to):
                status, body = self.move(name, to)
                self.assertEqual(status, 400)
                self.assertIn(words, body["error"])
        self.assertEqual(self.move("first", "Ready")[0], 200)
        self.assertIsInstance(CheckResult("Unit", "true", "passed").seconds, type(None))


if __name__ == "__main__":
    unittest.main()
