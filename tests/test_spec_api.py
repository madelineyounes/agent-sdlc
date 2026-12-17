import json
import tempfile
import unittest
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from coordinator.server import create_server
from coordinator.store import Store

PROJECT = {
    "id": "a6eec855-d52d-4359-a2b0-6b0871b0bbe2",
    "name": "Notes",
    "repository": "",
}
SOURCE = {
    "title": "Reference",
    "url": "https://example.org/source",
    "topic": "Navigation",
    "claim": "Saved projects need a stable URL.",
    "origin": "ai",
}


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

    def request(self, client, data=None, path="/api/spec"):
        if data is None:
            client.request("GET", f"{path}?project={PROJECT['id']}&revision=1")
        else:
            headers = {"Content-Type": "application/json"}
            client.request("POST", path, json.dumps(data), headers)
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
            empty = {"latest": None, "approved": None, "carries": []}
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

    def test_startup_does_not_wait_for_a_name_lookup(self):
        with (
            patch("socket.getfqdn", side_effect=AssertionError("Looked up a name.")),
            create_server(self.db, port=0) as server,
        ):
            self.assertGreater(server.server_port, 0)

    def test_stale_or_incomplete_revisions_cannot_be_approved(self):
        with self.client() as client:
            self.assertEqual(self.request(client, self.draft(criteria=""))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 400)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 409)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 409)
            self.assertIsNone(self.request(client)[1]["approved"])

    def test_ai_layout_accepts_only_a_reordering_of_existing_cards(self):
        first, second = str(uuid4()), str(uuid4())
        cards = [{"id": first, "text": "Original idea"}, {"id": second, "text": "Next"}]
        route = "/api/sketch-layout"
        environment = {
            "OPENAI_API_KEY": "test-placeholder",
            "AGENT_SDLC_LAYOUT_MODEL": "test",
        }
        with (
            self.client() as client,
            patch.dict("os.environ", environment),
            patch("coordinator.sketch_layout._request_layout") as model,
        ):
            for ids, status in (([second, first], 200), ([first, "unknown"], 400)):
                content = [{"type": "output_text", "text": json.dumps({"order": ids})}]
                message = {"type": "message", "content": content}
                model.return_value = {"output": [message]}
                actual, result = self.request(client, {"nodes": cards}, route)
                self.assertEqual(actual, status)
                if status == 200:
                    self.assertEqual(result, {"order": ids})
            self.assertEqual(model.call_args.args[2], cards)

    def test_github_sync_preserves_local_state_and_last_known_remote_status(self):
        with self.client() as client:
            self.assertEqual(self.request(client, self.draft())[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 200)
            task = {
                "id": str(uuid4()),
                "create": True,
                "project": PROJECT["id"],
                "revision": 1,
                "title": "Local plan",
                "tags": [],
                "prerequisites": [],
                "done": False,
            }
            self.assertEqual(self.request(client, task, "/api/tasks")[0], 200)
            links = {
                "project": task["project"],
                "revision": task["revision"],
                "id": task["id"],
                "issue": "https://github.com/team/repo/issues/12",
                "pull": "https://github.com/team/repo/pull/16",
            }
            with patch("coordinator.server.sync_github_link") as sync:
                sync.side_effect = lambda link: replace(
                    link, status="closed" if link.kind == "issue" else "merged"
                )
                status, board = self.request(client, links, "/api/task-github-links")
                self.assertEqual(status, 200)
                row = board["tasks"][0]
                self.assertFalse(row["done"])
                states = {link["kind"]: link["status"] for link in row["github_links"]}
                self.assertEqual(states, {"issue": "closed", "pull": "merged"})

                sync.side_effect = lambda link: replace(link, stale=True)
                status, board = self.request(client, links, "/api/task-github-links")
                self.assertEqual(status, 200)
                links_on_card = board["tasks"][0]["github_links"]
                self.assertTrue(all(link["stale"] for link in links_on_card))
                self.assertEqual(
                    {link["kind"]: link["status"] for link in links_on_card}, states
                )
                self.assertEqual(self.request(client, path="/api/tasks"), (200, board))

    def test_task_board_rejects_cycles_and_releases_dependents(self):
        def task(title, **changes):
            key = changes.get("id")
            return {
                "id": key or str(uuid4()),
                "create": key is None,
                "project": PROJECT["id"],
                "revision": 1,
                "title": title,
                "tags": [],
                "prerequisites": [],
                "done": False,
                **changes,
            }

        def save(client, title, **changes):
            return self.request(client, task(title, **changes), "/api/tasks")

        with self.client() as client:
            self.assertEqual(save(client, "Setup")[0], 409)
            self.assertEqual(self.request(client, self.draft())[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 200)
            status, board = save(client, "Setup", tags=["local", "pilot", "PILOT"])
            self.assertEqual(status, 200)
            setup = board["tasks"][0]
            setup_id = setup["id"]
            repeated = task("Setup", id=setup_id, create=True)
            self.assertEqual(self.request(client, repeated, "/api/tasks"), (200, board))
            self.assertEqual(save(client, "Write docs")[0], 200)
            status, board = save(client, "Verify", prerequisites=[setup["id"]])
            self.assertEqual(status, 200)
            rows = {row["title"]: row for row in board["tasks"]}
            self.assertEqual(sum(not row["blockers"] for row in rows.values()), 2)
            self.assertEqual(rows["Setup"]["tags"], ["local", "pilot"])
            self.assertEqual(rows["Verify"]["blockers"], [["task", setup["id"]]])
            verify = rows["Verify"]["id"]
            status, error = save(client, "Setup", id=setup_id, prerequisites=[verify])
            self.assertEqual(status, 400)
            self.assertIn("cycle", error["error"])
            self.assertIn('"Setup" to "Verify"', error["error"])
            self.assertEqual(self.request(client, path="/api/tasks"), (200, board))

            proposed = task("Setup Verify pilot", id=setup_id)
            status, preview = self.request(client, proposed, "/api/task-enhancements")
            self.assertEqual(status, 200)
            self.assertEqual(preview["tags"], ["pilot"])
            self.assertEqual(preview["prerequisites"], [])
            self.assertEqual(len(preview["rejected_edges"]), 1)
            rejected_edge = preview["rejected_edges"][0]
            self.assertIn('"Setup Verify pilot" to "Verify"', rejected_edge)
            self.assertEqual(self.request(client, path="/api/tasks"), (200, board))

            proposed = task("Test Setup for pilot")
            status, preview = self.request(client, proposed, "/api/task-enhancements")
            self.assertEqual(status, 200)
            self.assertEqual(preview["tags"], ["pilot"])
            self.assertEqual(preview["prerequisites"], [[setup_id, "Setup"]])
            self.assertEqual(preview["rejected_edges"], [])
            self.assertEqual(self.request(client, path="/api/tasks"), (200, board))
            status, updated = save(
                client, "Setup", id=setup["id"], tags=setup["tags"], done=True
            )
            self.assertEqual(status, 200)
            rows = {row["title"]: row for row in updated["tasks"]}
            self.assertTrue(rows["Setup"]["done"])
            self.assertEqual(rows["Verify"]["prerequisites"], [setup["id"]])
            self.assertEqual(rows["Verify"]["blockers"], [])

            proposed["tags"] = preview["tags"]
            proposed["prerequisites"] = [key for key, _ in preview["prerequisites"]]
            status, updated = self.request(client, proposed, "/api/tasks")
            self.assertEqual(status, 200)
            rows = {row["title"]: row for row in updated["tasks"]}
            self.assertEqual(rows["Test Setup for pilot"]["prerequisites"], [setup_id])
            self.assertEqual(rows["Test Setup for pilot"]["tags"], ["pilot"])

    def test_approving_a_new_revision_carries_tasks_forward(self):
        def task(title, **changes):
            return {
                "id": str(uuid4()),
                "create": True,
                "project": PROJECT["id"],
                "revision": 1,
                "title": title,
                "tags": ["pilot"],
                "prerequisites": [],
                "done": False,
                **changes,
            }

        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            setup = task("Setup")
            self.request(client, setup, "/api/tasks")
            self.request(client, {**setup, "create": False, "done": True}, "/api/tasks")
            verify = task("Verify", prerequisites=[setup["id"]])
            status, board = self.request(client, verify, "/api/tasks")
            self.assertEqual(status, 200)

            draft = self.draft(revision=1, journey="Open the board.")
            self.assertEqual(
                self.request(client, draft)[1]["carries"], ["Setup", "Verify"]
            )
            self.assertEqual(self.request(client, path="/api/tasks"), (200, board))
            status, approved = self.request(client, self.approval(2))
            self.assertEqual((status, approved["carries"]), (200, []))
            self.assertEqual(self.request(client, path="/api/tasks")[0], 409)
            tasks = Store(self.db).board_tasks(PROJECT["id"], 2)
            carried = json.loads(json.dumps([asdict(task) for task in tasks]))
            expected = [{**row, "needs_review": True} for row in board["tasks"]]
            self.assertEqual(carried, expected)
            self.assertEqual({row["created_revision"] for row in carried}, {1})
            confirm = {
                "action": "confirm",
                "project": PROJECT["id"],
                "revision": 2,
                "id": setup["id"],
            }
            status, confirmed = self.request(client, confirm, "/api/tasks")
            self.assertEqual(status, 200)
            waiting = [
                row["title"] for row in confirmed["tasks"] if row["needs_review"]
            ]
            self.assertEqual(waiting, ["Verify"])
            confirm["revision"] = 1
            self.assertEqual(self.request(client, confirm, "/api/tasks")[0], 409)
            edited = {**verify, "create": False, "revision": 2, "done": True}
            self.assertEqual(self.request(client, edited, "/api/tasks")[0], 200)

    def test_publishes_only_the_approved_revision_and_reconciles_after_restart(self):
        route = "/api/task-issue-publication"
        task = {
            "id": str(uuid4()),
            "create": True,
            "project": PROJECT["id"],
            "revision": 1,
            "title": "Local title",
            "tags": [],
            "prerequisites": [],
            "done": False,
        }
        context = {"project": PROJECT["id"], "revision": 1, "task": task["id"]}
        remote = []
        visible = False

        def github(method, path, data=None):
            self.assertIn("/repos/team/repo/issues", path)
            if method == "POST":
                remote.append({"number": 42, **data})
                raise TimeoutError("GitHub received the issue before timing out.")
            return remote if visible else []

        transport = "coordinator.github_links._issue_request"
        with patch(transport, side_effect=github) as api:
            with self.client() as client:
                self.assertEqual(self.request(client, self.draft())[0], 200)
                self.assertEqual(self.request(client, self.approval(1))[0], 200)
                self.assertEqual(self.request(client, task, "/api/tasks")[0], 200)
                draft = {
                    **context,
                    "action": "save",
                    "repository": "team/repo",
                    "title": "First version",
                    "body": "Issue description.",
                }
                status, board = self.request(client, draft, route)
                self.assertEqual(status, 200)
                first = board["tasks"][0]["issue_draft"]["id"]
                command = {**context, "action": "approve", "id": first}
                self.assertEqual(self.request(client, command, route)[0], 200)

                draft.update(id=first, title="Approved version")
                status, board = self.request(client, draft, route)
                self.assertEqual(status, 200)
                key = board["tasks"][0]["issue_draft"]["id"]
                command = {**context, "id": key, "action": "publish"}
                self.assertEqual(self.request(client, command, route)[0], 400)
                stale = {**command, "id": first, "action": "approve"}
                self.assertEqual(self.request(client, stale, route)[0], 409)
                api.assert_not_called()
                approve = {**command, "action": "approve"}
                self.assertEqual(self.request(client, approve, route)[0], 200)
                status, board = self.request(client, command, route)
                self.assertEqual(status, 200)
                self.assertEqual(board["tasks"][0]["issue_draft"]["state"], "pending")
                self.assertEqual(len(remote), 1)
                self.assertEqual(remote[0]["title"], "Approved version")
                self.assertEqual(self.request(client, command, route), (200, board))
                self.assertEqual(len(remote), 1)

            visible = True
            with self.client() as client:
                status, board = self.request(client, command, route)
                row = board["tasks"][0]
                self.assertEqual(status, 200)
                self.assertEqual(row["issue_draft"]["state"], "published")
                remote_url = "https://github.com/team/repo/issues/42"
                self.assertEqual(row["github_links"][0]["url"], remote_url)
                self.assertEqual(row["issue_draft"]["issue_url"], remote_url)
                self.assertEqual(self.request(client, command, route), (200, board))
                self.assertEqual(len(remote), 1)
                self.assertEqual(api.call_count, 3)
