import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from coordinator.runners import RunnerEvent
from coordinator.server import create_server
from coordinator.store import (
    Attempt,
    BoardTask,
    Check,
    CheckResult,
    LibraryItem,
    Project,
    Question,
    Source,
    StaleRevision,
    Store,
)

COMMIT = "a" * 40
CITED = Source("Guide", "https://example.com/guide", claim="Keep it short.")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "pilot.sqlite3")
        for key, name in (("p", "Pantry"), ("q", "Trail")):
            self.store.create_project(Project(key, name))

    def approve(self, *sources):
        project = Project("p", "Pantry")
        self.store.save_spec(project, None, "Open.", "It opens.", sources)
        self.store.approve_spec("p", 1, "Agreed")

    def titles(self):
        return tuple([item.title for item in group] for group in self.store.library())

    def test_an_item_is_reused_and_shows_every_project_that_links_to_it(self):
        dates = LibraryItem("pattern", "Dates", "", "Store calendar dates.")
        self.store.save_library_item(dates)
        with self.assertRaisesRegex(ValueError, "already has this"):
            self.store.save_library_item(dates)
        (item,), _ = self.store.library()
        self.assertEqual((item.added_by, item.projects), ("builder", ()))
        linked = Source("Dates", "", library=item.id)
        self.approve(linked)
        notes = {"notes": "", "sources": [{"title": "Dates", "library": item.id}]}
        self.store.save_document("q", "brainstorm", 0, notes)
        (item,), proposals = self.store.library()
        self.assertEqual(item.projects, ("Pantry", "Trail"))
        self.assertEqual(proposals, ())

    def test_proposals_give_a_reason_and_wait_for_the_builder(self):
        self.store.save_spec(Project("q", "Trail"), None, "J", "C", (CITED,))
        self.assertEqual(self.titles(), ([], []))
        self.approve(CITED)
        check = Check("Unit", "npm test")
        task = BoardTask("t", "Build", (), (), False, checks=(check,))
        self.store.save_board_task("p", 1, task, create=True)
        self.store.approve_checks("p", 1, "t", (check,))
        passed = CheckResult("Unit", "npm test", "passed")
        self.store.save_check_result("p", "t", COMMIT, passed)
        self.assertEqual(self.titles(), ([], ["Guide"]))
        self.store.approve_candidate("p", "t", COMMIT, "open")
        saved, proposals = self.store.library()
        self.assertEqual(saved, ())
        reasons = [item.reason for item in proposals]
        self.assertIn("approved spec for Pantry, revision 1", reasons[0])
        self.assertIn("approved commit for Build in Pantry", reasons[1])

        self.store.decide_library_proposal("npm test", save=True)
        self.store.decide_library_proposal(CITED.url, save=False)
        self.assertEqual(self.titles(), (["Unit"], []))
        with self.assertRaises(StaleRevision):
            self.store.decide_library_proposal(CITED.url, save=True)
        guide = LibraryItem("reference", "My guide", CITED.url, "")
        self.store.save_library_item(guide)
        self.assertEqual(self.titles(), (["My guide", "Unit"], []))

    def test_saving_a_pattern_leaves_an_open_question_open(self):
        self.approve()
        task = BoardTask("t", "Build", (), (), False)
        self.store.save_board_task("p", 1, task, create=True)
        self.store.create_attempt("p", 1, Attempt("a", "t", "", "queued"), 1)
        question = Question("Which dates?", "Calendar dates.", ("Calendar", "UTC"))
        asked = RunnerEvent("needs_input", "a", None, question=question)
        self.store.record_event("p", asked)
        pattern = LibraryItem("pattern", "Dates", "", "Use calendar dates.")
        self.store.save_library_item(pattern)
        task = self.store.board_tasks("p", 1)[0]
        self.assertEqual(
            (task.state, task.attempts[0].decision.answer), ("Waiting", "")
        )

    def test_the_api_validates_items(self):
        good = {"kind": "tool", "title": "Trace", "url": "", "detail": "See steps."}
        with create_server(self.store.path, port=0, runners={}) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            self.addCleanup(worker.join)
            self.addCleanup(server.shutdown)
            with closing(HTTPConnection("127.0.0.1", server.server_port)) as client:

                def send(body):
                    headers = {"Content-Type": "application/json"}
                    client.request("POST", "/api/library", json.dumps(body), headers)
                    response = client.getresponse()
                    return response.status, json.load(response)

                for change in (
                    {"kind": "other"},
                    {"title": " "},
                    {"url": "javascript:alert(1)"},
                    {"detail": ""},
                    {"kind": "check", "detail": "one\ntwo"},
                ):
                    status, _ = send({"action": "add", "item": {**good, **change}})
                    self.assertEqual(status, 400, change)
                status, data = send({"action": "add", "item": good})
                self.assertEqual((status, data["items"][0]["title"]), (200, "Trace"))
                missing = {"action": "save", "origin": str(uuid4())}
                self.assertEqual(send(missing)[0], 409)
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
