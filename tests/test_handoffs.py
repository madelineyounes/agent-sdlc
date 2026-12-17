import json
import shutil
import subprocess  # nosec B404: Runs the handoff command under test.
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from coordinator.handoffs import refresh_inbox
from coordinator.store import Handoff, Project, Store


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.inboxes = self.root / "inboxes"
        self.store = Store(self.root / "pilot.sqlite3")
        self.store.save_project(Project("notes", "Notes"))
        self.store.add_task("notes", "build", "Build")
        self.handoff = Handoff(
            "h-1", "notes", "build", "lead", "Review the parser.", ("commit:abc",)
        )
        self.store.send_handoff(self.handoff, ("tester", "reviewer"))

    def restart(self):
        self.store = Store(self.store.path)

    def inbox(self, recipient):
        path = refresh_inbox(self.store, self.inboxes, recipient)
        messages = json.loads(path.read_text(encoding="utf-8"))
        return [(message["id"], message["state"]) for message in messages]

    def test_two_recipients_acknowledge_separately_across_restart(self):
        self.store.acknowledge_handoff("h-1", "tester")
        self.store.acknowledge_handoff("h-1", "tester")
        self.restart()
        receipts = {"reviewer": "pending", "tester": "acknowledged"}
        self.assertEqual(self.store.handoff_receipts("h-1"), receipts)
        self.assertEqual(self.inbox("tester"), [])
        self.assertEqual(self.inbox("reviewer"), [("h-1", "pending")])

    def test_replay_after_restart_does_not_repeat_the_action(self):
        self.assertTrue(self.store.start_handoff("h-1", "reviewer"))
        self.restart()
        self.store.send_handoff(self.handoff, ("reviewer", "tester"))
        self.assertEqual(self.inbox("reviewer"), [("h-1", "started")])
        self.assertFalse(self.store.start_handoff("h-1", "reviewer"))
        self.assertTrue(self.store.start_handoff("h-1", "tester"))

    def test_a_deleted_inbox_is_rebuilt_from_the_database(self):
        second = replace(self.handoff, id="h-0", body="Then the writer.")
        self.store.send_handoff(second, ("reviewer",))
        expected = [("h-1", "pending"), ("h-0", "pending")]
        self.assertEqual(self.inbox("reviewer"), expected)
        shutil.rmtree(self.inboxes)
        self.restart()
        self.assertEqual(self.inbox("reviewer"), expected)
        self.assertEqual(
            [path.name for path in self.inboxes.iterdir()], ["reviewer.json"]
        )

    def test_invalid_or_conflicting_messages_are_rejected(self):
        changed = replace(self.handoff, body="Something else.")
        new = replace(self.handoff, id="h-2")
        for handoff, recipients in (
            (changed, ("tester", "reviewer")),
            (self.handoff, ("tester",)),
            (new, ("../escape",)),
            (new, ()),
            (replace(new, evidence=()), ("tester",)),
            (replace(new, task_id="missing"), ("tester",)),
        ):
            with self.subTest(handoff), self.assertRaises(ValueError):
                self.store.send_handoff(handoff, recipients)
        with self.assertRaisesRegex(ValueError, "not addressed"):
            self.store.start_handoff("h-1", "stranger")

    def test_the_command_delivers_and_claims_once(self):
        def run(*args):
            command = [sys.executable, "-m", "coordinator.handoffs"]
            paths = ["--db", self.store.path, "--inboxes", self.inboxes]
            return subprocess.run(  # nosec B603: Fixed module and test paths.
                [*command, *map(str, paths), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        task = ("--project", "notes", "--task", "build", "--from", "lead")
        sent = run("send", *task, "--to", "tester", "--evidence", "log.txt", "Check")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        key = sent.stdout.strip()
        self.assertTrue((self.inboxes / "tester.json").exists())
        self.assertEqual(run("start", key, "tester").returncode, 0)
        self.assertEqual(run("start", key, "tester").returncode, 1)
        self.assertEqual(run("ack", key, "tester").returncode, 0)
        messages = json.loads(run("inbox", "tester").stdout)
        self.assertEqual([message["id"] for message in messages], ["h-1"])
