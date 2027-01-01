import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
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

    def test_look_asks_about_evidence_and_replies_survive_restart(self):
        self.approve(CITED)
        self.store.look_for_library_proposals()
        question = self.store.library_proposal(CITED.url).discussion[0]
        self.assertEqual(question.author, "arachne")
        self.assertIn("approved spec for Pantry, revision 1", question.text)
        self.store.look_for_library_proposals()
        self.store.reply_library_proposal(CITED.url, "Use it for the first screen.")
        reopened = Store(self.store.path)
        saved, (proposal,) = reopened.library()
        self.assertEqual(saved, ())
        self.assertEqual(
            [(message.author, message.text) for message in proposal.discussion],
            [("arachne", question.text), ("builder", "Use it for the first screen.")],
        )
        reopened.decide_library_proposal(CITED.url, save=False)
        with self.assertRaises(StaleRevision):
            reopened.reply_library_proposal(CITED.url, "Too late.")

    def test_builder_proposal_requires_a_reply_before_it_is_saved(self):
        item = LibraryItem("pattern", "Dates", "", "Store calendar dates.")
        self.store.propose_library_item(item)
        saved, (proposal,) = self.store.library()
        self.assertEqual(saved, ())
        self.assertEqual(proposal.added_by, "builder")
        self.assertEqual(proposal.discussion[0].author, "arachne")
        with self.assertRaisesRegex(ValueError, "Reply to Arachne"):
            self.store.decide_library_proposal(proposal.origin, save=True)
        with self.assertRaisesRegex(ValueError, "already an open proposal"):
            self.store.propose_library_item(item)
        self.store.reply_library_proposal(proposal.origin, "Use it for expiry dates.")
        self.store.decide_library_proposal(proposal.origin, save=True)
        (saved_item,), proposals = self.store.library()
        self.assertEqual(proposals, ())
        self.assertEqual(saved_item.discussion[-1].text, "Use it for expiry dates.")

    def test_use_in_project_keeps_notes_and_reuses_the_reference_once(self):
        self.store.save_library_item(
            LibraryItem("check", "Unit checks", "", "npm test")
        )
        (item,), _ = self.store.library()
        self.store.save_document(
            "q",
            "brainstorm",
            0,
            {
                "notes": "Existing note",
                "sources": [{"title": CITED.title, "url": CITED.url}],
            },
        )
        saved = self.store.use_library_item("q", item.id)
        self.assertEqual(saved.version, 2)
        self.assertEqual(saved.content["notes"], "Existing note")
        self.assertEqual(len(saved.content["sources"]), 2)
        self.assertEqual(saved.content["sources"][1]["library"], item.id)
        self.assertEqual(saved.content["sources"][1]["claim"], "npm test")
        self.assertEqual(self.store.use_library_item("q", item.id), saved)
        (linked,), _ = self.store.library()
        self.assertEqual(linked.projects, ("Trail",))
        with self.assertRaisesRegex(ValueError, "could not be found"):
            self.store.use_library_item("q", "missing")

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

    def test_library_trial_dispatches_only_the_chosen_task_without_saving(self):
        project = Project(str(uuid4()), "Trial project")
        task = BoardTask(
            str(uuid4()), "Try the list", (), (), False, criteria=("AC-1",)
        )
        self.store.save_spec(project, None, "Open.", "It opens.", (CITED,))
        self.store.approve_spec(project.id, 1, "Agreed")
        self.store.save_board_task(project.id, 1, task, create=True)
        self.store.save_checkout(project.id, str(self.store.path.parent))
        other = Project(str(uuid4()), "Other project")
        self.store.create_project(other)
        with create_server(self.store.path, port=0, runners={}) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                with closing(HTTPConnection("127.0.0.1", server.server_port)) as client:

                    def send(body):
                        client.request(
                            "POST",
                            "/api/library",
                            json.dumps(body),
                            {"Content-Type": "application/json"},
                        )
                        response = client.getresponse()
                        return response.status, json.load(response)

                    status, data = send({"action": "look"})
                    self.assertEqual(status, 200)
                    self.assertEqual(data["items"], [])
                    self.assertEqual(
                        data["proposals"][0]["discussion"][0]["author"], "arachne"
                    )
                    trial = {
                        "action": "try",
                        "origin": CITED.url,
                        "project": project.id,
                        "revision": 1,
                        "task": task.id,
                        "runner": "route",
                    }
                    with patch("coordinator.attempts.Attempts.start") as start:
                        status, data = send(trial)
                        self.assertEqual(status, 200)
                        self.assertEqual(data["items"], [])
                        self.assertEqual(
                            start.call_args.args, (project.id, 1, task.id, "route")
                        )
                        self.assertIn(CITED.url, start.call_args.kwargs["guidance"])
                        self.assertIn(
                            "this task only", start.call_args.kwargs["guidance"]
                        )
                        self.assertEqual(send({**trial, "task": str(uuid4())})[0], 400)
                        start.assert_called_once()
                    self.assertEqual(
                        send(
                            {
                                "action": "reply",
                                "origin": CITED.url,
                                "text": "Use it here.",
                            }
                        )[0],
                        200,
                    )
                    status, data = send({"action": "save", "origin": CITED.url})
                    self.assertEqual(status, 200)
                    item_id = data["items"][0]["id"]
                    status, data = send(
                        {"action": "use", "id": item_id, "project": other.id}
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(
                        data["brainstorm"]["content"]["sources"][0]["library"], item_id
                    )
                    self.assertEqual(data["items"][0]["projects"], [other.name])
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
