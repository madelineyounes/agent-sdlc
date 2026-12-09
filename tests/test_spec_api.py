import json
import tempfile
import unittest
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from coordinator.server import create_server
from coordinator.store import Store

PROJECT = {
    "id": "a6eec855-d52d-4359-a2b0-6b0871b0bbe2",
    "name": "Notes",
    "repository": "",
}
SOURCE = {"title": "Reference", "url": "https://example.org/source"}


class SpecTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.db = Path(workspace.name) / "pilot.sqlite3"

    @contextmanager
    def client(self):
        with create_server(self.db, port=0) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                with closing(HTTPConnection("127.0.0.1", server.server_port)) as client:
                    yield client
            finally:
                server.shutdown()
                worker.join()

    def request(self, client, data=None):
        if data is None:
            client.request("GET", f"/api/spec?project={PROJECT['id']}")
        else:
            headers = {"Content-Type": "application/json"}
            client.request("POST", "/api/spec", json.dumps(data), headers)
        response = client.getresponse()
        return response.status, json.load(response)

    def draft(self, **changes):
        return {
            "action": "save",
            "project": PROJECT,
            "revision": None,
            "journey": "Open a project.",
            "criteria": "The project opens.",
            "sources": [SOURCE],
            **changes,
        }

    def approval(self, revision):
        return {
            "action": "approve",
            "project": PROJECT["id"],
            "revision": revision,
            "rationale": "The journey and checks agree.",
        }

    def test_approved_content_and_sources_survive_edit_and_restart(self):
        with self.client() as client:
            empty = {"latest": None, "approved": None}
            self.assertEqual(self.request(client), (200, empty))
            status, saved = self.request(client, self.draft())
            self.assertEqual(status, 200)
            self.assertEqual(saved["latest"]["sources"], [SOURCE])
            status, approved = self.request(client, self.approval(1))
            self.assertEqual(status, 200)
            self.assertEqual(approved["latest"], approved["approved"])
            status, changed = self.request(
                client, self.draft(revision=1, journey="Open the board.", sources=[])
            )
            self.assertEqual(status, 200)
            self.assertEqual(changed["latest"]["number"], 2)
            self.assertIsNone(changed["latest"]["rationale"])
            self.assertEqual(changed["approved"], approved["approved"])

        with self.client() as client:
            self.assertEqual(self.request(client), (200, changed))
        decisions = Store(self.db).load_project(PROJECT["id"]).decisions
        self.assertEqual(decisions[0].rationale, self.approval(1)["rationale"])

    def test_stale_or_incomplete_revisions_cannot_be_approved(self):
        with self.client() as client:
            self.assertEqual(self.request(client, self.draft(criteria=""))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 400)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 409)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 409)
            self.assertIsNone(self.request(client)[1]["approved"])
