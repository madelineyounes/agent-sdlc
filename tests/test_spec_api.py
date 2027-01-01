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
from coordinator.store import Store, spec_criteria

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
    "library": "",
}

DETAILS = {"goal": "", "criteria": [], "checks": []}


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

    def page(self, client, path):
        client.request("GET", path)
        response = client.getresponse()
        response.read()
        return response.status, response.getheader("Location")

    def test_only_pages_meant_for_a_browser_are_served(self):
        with self.client() as client:
            for path in ("/web/index.html", "/web/theme.css", "/web/library.html"):
                self.assertEqual(self.page(client, path)[0], 200, path)
            for path in (
                "/README.md",
                "/coordinator/server.py",
                "/.git/config",
                "/web/",
                "/web/../README.md",
                "/web/%2e%2e/README.md",
                "/web/missing.html",
                "/prototype/plan.html",
            ):
                self.assertEqual(self.page(client, path)[0], 404, path)
            self.assertEqual(self.page(client, "/"), (302, "/web/index.html?startup=1"))
            saved = f"?project={PROJECT['id']}"
            workspace = (302, f"/web/project.html{saved}")
            self.assertEqual(self.page(client, f"/{saved}"), workspace)
            encoded = (302, "/web/project.html?project=a%0D%0Ab")
            self.assertEqual(self.page(client, "/?project=a%0d%0ab"), encoded)

    def test_build_says_what_it_needs_and_previews_only_running_work(self):
        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            status, build = self.request(client, path="/api/build")
            self.assertEqual(status, 200)
            self.assertFalse(build["available"])
            self.assertEqual(build["previews"], {})
            preview = {"project": PROJECT["id"], "revision": 1, "action": "preview"}
            preview |= {"attempt": str(uuid4()), "launch": "python -m http.server"}
            status, refused = self.request(client, preview, "/api/build")
            self.assertEqual(status, 400)
            self.assertIn("still running", refused["error"])
            status, _ = self.request(client, {**preview, "action": "go"}, "/api/build")
            self.assertEqual(status, 400)

    def test_the_overview_says_what_waits_in_each_project(self):
        with self.client() as client:
            self.request(client, self.draft())
            _, overview = self.request(client, path="/api/overview")
        (project,) = overview["projects"]
        self.assertEqual((project["name"], project["revision"]), ("Notes", None))
        self.assertEqual([need["kind"] for need in project["needs"]], ["spec"])
        self.assertEqual(project["checkout"], "")
        self.assertEqual(project["last_activity"], "")
        self.assertEqual(overview["proposals"], [])

    def test_attaching_a_repository_saves_its_plan(self):
        plan = {"repository": "example/pantry", "issues": [], "documents": []}
        plan["url"] = "https://github.com/example/pantry"
        body = {"action": "attach", "id": PROJECT["id"], "repository": "example/pantry"}
        with self.client() as client, patch("coordinator.server.read_plan") as read:
            read.side_effect = ValueError("GitHub could not find that repository.")
            status, answer = self.request(client, body, "/api/plan")
            self.assertEqual((status, answer), (400, {"error": str(read.side_effect)}))
            _, listed = self.request(client, path="/api/overview")
            self.assertEqual(listed["projects"], [])
            read.side_effect, read.return_value = None, plan
            status, answer = self.request(client, body, "/api/plan")
            self.assertEqual((status, answer["project"]["name"]), (200, "pantry"))
            saved = self.request(client, path="/api/plan")
            self.assertEqual(saved, (200, {"plan": plan}))

    def test_a_very_long_criterion_is_read_quickly(self):
        # A pattern that backtracks takes minutes on these lines.
        spaces, digits = " " * 200_000, "9" * 200_000
        text = f"AC-1: a{spaces}b{spaces}\nAC-{digits}"
        self.assertEqual(spec_criteria(text), {"AC-1": f"a{spaces}b"})

    def test_stale_or_incomplete_revisions_cannot_be_approved(self):
        with self.client() as client:
            self.assertEqual(self.request(client, self.draft(criteria=""))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 400)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 409)
            self.assertEqual(self.request(client, self.draft(revision=1))[0], 409)
            self.assertIsNone(self.request(client)[1]["approved"])

    def test_ai_tidy_keeps_to_the_existing_cards(self):
        first, second, third = (str(uuid4()) for _ in range(3))
        cards = [{"id": key, "text": "Idea"} for key in (first, second, third)]
        group = {"name": " Adding ", "nodes": [second, first]}
        alone = {"name": "Alone", "nodes": [third]}
        clean = [{"id": key, "text": "Clear idea"} for key in (third, first, second)]
        cases = (
            ("group", [group, alone], [{**group, "name": "Adding"}]),
            ("group", [], []),
            ("group", [{**group, "nodes": [first, "unknown"]}], None),
            ("group", [group, {**group, "name": "Again"}], None),
            ("group", [{**group, "name": " "}], None),
            ("wording", clean, clean),
            ("wording", clean[:2], None),
            ("wording", [*clean[:2], {"id": second, "text": " "}], None),
            ("wording", [*clean[:2], {"id": second, "text": "x" * 401}], None),
            ("wording", "nothing", None),
        )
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
            for action, answer, expected in cases:
                name = "groups" if action == "group" else "texts"
                content = [{"type": "output_text", "text": json.dumps({name: answer})}]
                message = {"type": "message", "content": content}
                model.return_value = {"output": [message]}
                body = {"action": action, "nodes": cards}
                with self.subTest(action=action, answer=answer):
                    status, result = self.request(client, body, route)
                    self.assertEqual(status, 400 if expected is None else 200)
                    if expected is not None:
                        self.assertEqual(result, {name: expected})
            self.assertEqual(model.call_args.args[2], cards)
            body = {"action": "invent", "nodes": cards}
            self.assertEqual(self.request(client, body, route)[0], 400)

    def test_source_suggestions_send_only_the_topic(self):
        with (
            self.client() as client,
            patch(
                "coordinator.sketch_layout.ask_structured",
                return_value=[dict(SOURCE, origin="builder")],
            ) as model,
        ):
            self.assertEqual(self.request(client, self.draft())[0], 200)
            body = {
                "action": "suggest_sources",
                "topic": "Navigation",
                "project": PROJECT["id"],
            }
            status, result = self.request(client, body, "/api/projects")
            self.assertEqual(status, 200, result)
            self.assertEqual(result["sources"], [SOURCE])
            self.assertEqual(model.call_args.args[0], [{"topic": "Navigation"}])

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
                **DETAILS,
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
                **DETAILS,
                "done": False,
                **changes,
            }

        def save(client, title, **changes):
            return self.request(client, task(title, **changes), "/api/tasks")

        with self.client() as client:
            self.assertEqual(save(client, "Setup")[0], 409)
            self.assertEqual(self.request(client, self.draft())[0], 200)
            self.assertEqual(self.request(client, self.approval(1))[0], 200)
            status, board = save(
                client,
                "Setup",
                tags=["local", "pilot", "PILOT"],
                milestone="Pilot",
                milestone_due="2027-01-15",
            )
            self.assertEqual(status, 200)
            setup = board["tasks"][0]
            setup_id = setup["id"]
            repeated = task("Setup", id=setup_id, create=True)
            self.assertEqual(self.request(client, repeated, "/api/tasks"), (200, board))
            self.assertEqual(save(client, "Write docs")[0], 200)
            status, board = save(
                client,
                "Verify",
                prerequisites=[setup["id"]],
                milestone="Pilot",
                milestone_due="2027-01-20",
            )
            self.assertEqual(status, 200)
            rows = {row["title"]: row for row in board["tasks"]}
            self.assertEqual(sum(not row["blockers"] for row in rows.values()), 2)
            self.assertEqual(rows["Setup"]["tags"], ["local", "pilot"])
            self.assertEqual(rows["Setup"]["milestone"], "Pilot")
            self.assertEqual(rows["Setup"]["milestone_due"], "2027-01-20")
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

            proposed = task("Test Setup for pilot", criteria=["AC-1"])
            status, preview = self.request(client, proposed, "/api/task-enhancements")
            self.assertEqual(status, 200)
            self.assertEqual(preview["tags"], ["pilot"])
            self.assertEqual(preview["prerequisites"], [[setup_id, "Setup"]])
            self.assertEqual(preview["rejected_edges"], [])
            self.assertEqual(preview["checks"][0]["name"], "Review AC-1")
            self.assertEqual(preview["checks"][0]["criteria"], ["AC-1"])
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
            proposed["checks"] = preview["checks"]
            status, updated = self.request(client, proposed, "/api/tasks")
            self.assertEqual(status, 200)
            rows = {row["title"]: row for row in updated["tasks"]}
            self.assertEqual(rows["Test Setup for pilot"]["prerequisites"], [setup_id])
            self.assertEqual(rows["Test Setup for pilot"]["tags"], ["pilot"])
            self.assertEqual(
                rows["Test Setup for pilot"]["checks"][0]["criteria"], ["AC-1"]
            )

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
                **DETAILS,
                "done": False,
                **changes,
            }

        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            setup = task("Setup")
            self.request(client, setup, "/api/tasks")
            self.request(client, {**setup, "create": False, "done": True}, "/api/tasks")
            verify = task("Verify", prerequisites=[setup["id"]], criteria=["AC-1"])
            status, board = self.request(client, verify, "/api/tasks")
            self.assertEqual(status, 200)

            draft = self.draft(revision=1, criteria="AC-1: It opens quickly.")
            self.assertEqual(
                self.request(client, draft)[1]["carries"],
                [["Setup", False], ["Verify", True]],
            )
            status, now = self.request(client, path="/api/tasks")
            waiting = [need["kind"] for need in now.pop("needs")]
            self.assertEqual((status, waiting), (200, ["spec"]))
            self.assertEqual(now, {k: v for k, v in board.items() if k != "needs"})
            status, approved = self.request(client, self.approval(2))
            self.assertEqual((status, approved["carries"]), (200, []))
            self.assertEqual(self.request(client, path="/api/tasks")[0], 409)
            tasks = Store(self.db).board_tasks(PROJECT["id"], 2)
            carried = json.loads(json.dumps([asdict(task) for task in tasks]))
            expected = [
                {**row, "needs_review": row["title"] == "Verify"}
                for row in board["tasks"]
            ]
            self.assertEqual(carried, expected)
            self.assertEqual({row["created_revision"] for row in carried}, {1})
            confirm = {
                "action": "confirm",
                "project": PROJECT["id"],
                "revision": 2,
                "id": verify["id"],
            }
            status, confirmed = self.request(client, confirm, "/api/tasks")
            self.assertEqual(status, 200)
            self.assertFalse(any(row["needs_review"] for row in confirmed["tasks"]))
            confirm["revision"] = 1
            self.assertEqual(self.request(client, confirm, "/api/tasks")[0], 409)
            edited = {**verify, "create": False, "revision": 2, "done": True}
            self.assertEqual(self.request(client, edited, "/api/tasks")[0], 200)

    def test_criteria_keep_their_numbers_and_flag_only_the_tasks_they_change(self):
        def task(title, *criteria):
            return {
                "id": str(uuid4()),
                "create": True,
                "project": PROJECT["id"],
                "revision": 1,
                "title": title,
                "tags": [],
                "prerequisites": [],
                "done": False,
                "goal": "Reopen saved work.",
                "criteria": list(criteria),
                "checks": [],
            }

        first = "## Must\n- [ ] It opens.\n2. Notes save.\n\nIt syncs."
        numbered = (
            "## Must\n- [ ] AC-1: It opens.\n2. AC-2: Notes save.\n\nAC-3: It syncs."
        )
        with self.client() as client:
            state = self.request(client, self.draft(criteria=first))[1]
            self.assertEqual(state["latest"]["criteria"], numbered)
            repeated = self.request(client, self.draft(criteria=first, revision=1))[1]
            self.assertEqual(repeated, state)
            self.request(client, self.approval(1))
            invented = task("Invented", "AC-9")
            self.assertEqual(self.request(client, invented, "/api/tasks")[0], 400)
            for row in (task("Open", "AC-1"), task("Save", "AC-2"), task("Plan")):
                self.assertEqual(self.request(client, row, "/api/tasks")[0], 200)

            # AC-1 is reworded, AC-2 moves, AC-3 goes, and its number is not reused.
            second = "AC-2: Notes save.\nIt prints.\nAC-1: It opens quickly."
            state = self.request(client, self.draft(criteria=second, revision=1))[1]
            expected = "AC-2: Notes save.\nAC-4: It prints.\nAC-1: It opens quickly."
            self.assertEqual(state["latest"]["criteria"], expected)
            carries = [["Open", True], ["Plan", False], ["Save", False]]
            self.assertEqual(state["carries"], carries)
            self.request(client, self.approval(2))
            tasks = Store(self.db).board_tasks(PROJECT["id"], 2)
            self.assertEqual([[t.title, t.needs_review] for t in tasks], carries)
            self.assertEqual(tasks[0].criteria, ("AC-1",))
            duplicate = self.draft(criteria="AC-1: One.\nAC-1: Two.", revision=2)
            self.assertEqual(self.request(client, duplicate)[0], 400)

    def test_github_permissions_use_the_saved_repository_and_hide_credentials(self):
        from coordinator.server import github_access

        with (
            patch.dict("os.environ", {"AGENT_SDLC_GITHUB_TOKEN": str(uuid4())}),
            patch("coordinator.server.read_github") as read,
        ):
            read.side_effect = [
                {"login": "builder"},
                {"permissions": {"pull": True, "push": False}},
            ]
            result = github_access("https://github.com/owner/project.git")
            self.assertEqual(result, {"login": "builder", "permissions": ["pull"]})
            self.assertEqual(read.call_args.args, ("/repos/owner/project",))

    def test_run_limits_are_validated_and_saved(self):
        limits = {"minutes": 30, "quiet_minutes": 5, "dollars": 1.5, "retries": 2}
        body = {"action": "limits", "project": PROJECT["id"], "revision": 1, **limits}
        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            for invalid in (
                {"minutes": 0},
                {"minutes": float("nan")},
                {"dollars": -1},
                {"retries": 1.5},
                {"retries": True},
                {"quiet_minutes": "5"},
            ):
                result = self.request(client, {**body, **invalid}, "/api/attempts")
                self.assertEqual(result[0], 400, invalid)
            status, board = self.request(client, body, "/api/attempts")
            self.assertEqual((status, board["limits"]), (200, limits))

    def test_a_second_browser_sees_projects_and_cannot_overwrite_newer_work(self):
        route = "/api/projects"
        ids = [str(uuid4()) for _ in range(2)]
        nodes = [
            {"id": key, "kind": "box", "text": "Café", "x": 16, "y": 16} for key in ids
        ]
        sketch = {"nodes": nodes, "edges": [{"from": ids[0], "to": ids[1]}]}
        notes = {"notes": "Idea\n", "sources": []}
        project = PROJECT["id"]

        def save(action, version, content):
            body = {"action": action, "project": project, "version": version}
            return self.request(client, {**body, "content": content}, route)

        with self.client() as client:
            self.assertEqual(save("brainstorm", 0, notes)[0], 400)
            create = {"action": "create", "project": PROJECT}
            self.assertEqual(self.request(client, create, route)[0], 200)
            self.assertEqual(self.request(client, create, route)[0], 400)
            self.assertEqual(save("brainstorm", 0, notes)[1]["version"], 1)
            self.assertEqual(save("sketch", 0, sketch)[1]["version"], 1)
            self.assertEqual(save("brainstorm", 1, {**notes, "notes": "B"})[0], 200)
            self.assertEqual(save("brainstorm", 1, notes)[0], 409)
            point = {**nodes[0], "kind": "drawing", "points": [[0, 5], [4, 9]]}
            for change in (
                {"nodes": nodes[:1]},
                {"nodes": [{**nodes[0], "color": "url(x)"}, nodes[1]]},
                {"nodes": [{**nodes[0], "stroke": "red"}, nodes[1]]},
                {"nodes": [{**nodes[0], "fill": "none"}, nodes[1]]},
                {"nodes": [{**nodes[0], "library": "item"}, nodes[1]]},
                {"nodes": [{**point, "points": [[0, 0]] * 301}, nodes[1]]},
                {"nodes": [{**point, "points": [[0, -1]]}, nodes[1]]},
                {"groups": [{"name": "A", "nodes": [ids[0], ids[0]]}]},
                {"groups": [{"name": "A", "nodes": [str(uuid4())]}]},
                {"groups": [{"name": " ", "nodes": ids}]},
                {"nodes": [nodes[0], nodes[0]]},
                {"nodes": [{**nodes[0], "x": 9_999}, nodes[1]]},
                {"nodes": [{**nodes[0], "text": "x" * 401}, nodes[1]]},
                {"nodes": [{**nodes[0], "kind": "script"}, nodes[1]]},
            ):
                status = save("sketch", 1, {**sketch, **change})[0]
                self.assertEqual(status, 400, change)
        with self.client() as client:
            client.request("GET", route)
            listed = json.load(client.getresponse())
            self.assertEqual(listed, {"projects": [PROJECT]})
            status, found = self.request(client, None, route)
            self.assertEqual((status, found["project"]), (200, PROJECT))
            self.assertEqual(found["brainstorm"]["content"]["notes"], "B")
            # A board from an older version gains the parts it did not have.
            extra = {"color": "paper", "stroke": "ink", "fill": "solid"}
            extra |= {"library": "", "points": []}
            filled = [{**node, **extra} for node in nodes]
            board = {**sketch, "nodes": filled, "groups": []}
            self.assertEqual(found["sketch"]["content"], {**board, "undo": None})
            groups = [{"name": "Adding", "nodes": ids}]
            pencil = [{**point, **extra, "points": point["points"]}, filled[1]]
            before = {**board, "label": "Group notes", "at": "2026-12-22T10:00:00Z"}
            newer = {**board, "nodes": pencil, "groups": groups, "undo": before}
            self.assertEqual(save("sketch", 1, newer)[0], 200)
            found = self.request(client, None, route)[1]
            self.assertEqual(found["sketch"]["content"], newer)
            legacy = save("sketch", 2, {**sketch, "undo": nodes})[1]["content"]
            self.assertEqual(legacy["undo"]["nodes"], filled)
            self.assertEqual(legacy["undo"]["label"], "Tidy the layout")

    def test_importing_keeps_what_the_coordinator_already_has(self):
        route = "/api/projects"
        body = {"action": "import", "project": PROJECT, "sketch": None}
        old = {"notes": "Old", "sources": []}
        with self.client() as client:
            self.request(client, self.draft())
            result = self.request(client, {**body, "brainstorm": old}, route)
            self.assertEqual(result, (200, {"kept": []}))
            result = self.request(client, {**body, "brainstorm": old}, route)
            self.assertEqual(result[1], {"kept": []})
            newer = {**old, "notes": "Other"}
            result = self.request(client, {**body, "brainstorm": newer}, route)
            self.assertEqual(result[1], {"kept": ["brainstorm"]})
            found = self.request(client, None, route)[1]
            self.assertEqual(found["brainstorm"]["content"], old)
            self.assertNotIn("sketch", found)

    def test_an_answer_needs_a_choice_and_a_reason(self):
        ids = {"project": PROJECT["id"], "revision": 1, "attempt": str(uuid4())}
        body = {"action": "answer", **ids, "answer": "Blue", "reason": "It fits."}
        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            for invalid in ({"answer": " "}, {"reason": ""}, {"answer": 1}, {}):
                result = self.request(client, {**body, **invalid}, "/api/attempts")
                self.assertEqual(result[0], 400, invalid)

    def test_a_changed_check_needs_approval_again(self):
        unit = {"name": "Unit tests", "command": "python -m unittest"}
        review = {"name": "Design review", "command": ""}
        task = {
            "id": str(uuid4()),
            "create": True,
            "project": PROJECT["id"],
            "revision": 1,
            "title": "Open",
            "tags": [],
            "prerequisites": [],
            "done": False,
            "goal": "",
            "criteria": [],
            "checks": [{**unit, "approved": True}, review],
        }

        def approved(result):
            self.assertEqual(result[0], 200, result[1])
            return [check["approved"] for check in result[1]["tasks"][0]["checks"]]

        with self.client() as client:
            self.request(client, self.draft())
            self.request(client, self.approval(1))
            for checks in ([unit] * 2, [{"name": "", "command": "true"}], [None]):
                invalid = {**task, "checks": checks}
                self.assertEqual(self.request(client, invalid, "/api/tasks")[0], 400)
            saved = self.request(client, task, "/api/tasks")
            self.assertEqual(approved(saved), [False, False])
            approval = {**task, "action": "approve-checks"}
            stale = {**approval, "checks": [unit]}
            self.assertEqual(self.request(client, stale, "/api/tasks")[0], 409)
            result = self.request(client, approval, "/api/tasks")
            self.assertEqual(approved(result), [True, True])
            changed = {
                **task,
                "create": False,
                "checks": [{**unit, "command": "true"}, review],
            }
            result = self.request(client, changed, "/api/tasks")
            self.assertEqual(approved(result), [False, True])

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
            **DETAILS,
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
