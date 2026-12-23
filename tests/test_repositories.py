import base64
import json
import subprocess  # nosec B404: Builds a local repository to clone.
import tempfile
import unittest
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from coordinator.repositories import (
    ACTIONS,
    WORKFLOW_PATH,
    check_workflow,
    clone,
    proposals,
    render_workflow,
    stack_of,
)
from coordinator.server import create_server
from coordinator.store import BoardTask, Check, LibraryItem, SpecRevision

PROJECT = {"id": "b1d2e3f4-0000-4000-8000-000000000001", "name": "Pantry"}


class FakeGitHub:
    """Enough of the GitHub API to create repositories and open pull requests."""

    def __init__(self, login="builder", can_admin=True, can_workflow=True):
        self.login = login
        self.can_admin = can_admin
        self.can_workflow = can_workflow
        self.repos = {}
        self.objects = {}
        self.calls = []
        self.drop_next_post = False
        self.pulls = []
        self.count = 0

    def _sha(self):
        self.count += 1
        return f"{self.count:040x}"

    def _repo(self, owner, name, files):
        tree = self._sha()
        self.objects[tree] = {"tree": [{"path": p} for p in files]}
        commit = self._sha()
        self.objects[commit] = {"tree": {"sha": tree}}
        self.repos[f"{owner}/{name}"] = {
            "default_branch": "main",
            "refs": {"main": commit},
            "contents": {},
        }

    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        path = path.split("?")[0]
        parts = path.strip("/").split("/")
        if path == "/user":
            return 200, {"login": self.login}
        if path == "/user/orgs":
            return 200, [{"login": "kitchen"}]
        if method == "POST" and path in ("/user/repos", "/orgs/kitchen/repos"):
            if not self.can_admin:
                return 403, {"message": "Resource not accessible"}
            owner = self.login if path == "/user/repos" else "kitchen"
            self._repo(owner, body["name"], ["README.md"])
            self.repos[f"{owner}/{body['name']}"]["private"] = body["private"]
            if self.drop_next_post:
                self.drop_next_post = False
                raise ValueError("GitHub did not answer.")
            return 201, {"default_branch": "main"}
        repo = "/".join(parts[1:3])
        found = self.repos.get(repo)
        if parts[0] != "repos" or not found:
            return 404, {"message": "Not Found"}
        rest = parts[3:]
        if not rest:
            return 200, {"default_branch": found["default_branch"]}
        if rest[:3] == ["git", "ref", "heads"]:
            ref = "/".join(rest[3:])
            if ref not in found["refs"]:
                return 404, {}
            return 200, {"object": {"sha": found["refs"][ref]}}
        if rest == ["git", "refs"] and method == "POST":
            found["refs"][body["ref"].removeprefix("refs/heads/")] = body["sha"]
            return 201, {}
        if rest[:2] == ["git", "commits"] and method == "GET":
            return 200, self.objects[rest[2]]
        if rest[:2] == ["git", "trees"] and method == "GET":
            return 200, self.objects[rest[2]]
        if rest == ["git", "blobs"]:
            return 201, {"sha": self._sha()}
        if rest == ["git", "trees"]:
            sha = self._sha()
            self.objects[sha] = {"tree": body["tree"]}
            return 201, {"sha": sha}
        if rest == ["git", "commits"]:
            sha = self._sha()
            self.objects[sha] = {
                "tree": {"sha": body["tree"]},
                "parents": body["parents"],
            }
            return 201, {"sha": sha}
        if rest[:3] == ["git", "refs", "heads"] and method == "PATCH":
            if not self.can_workflow:
                return 404, {"message": "Not Found"}
            found["refs"]["/".join(rest[3:])] = body["sha"]
            return 200, {}
        if rest[0] == "contents":
            name = "/".join(rest[1:])
            if method == "GET":
                if name not in found["contents"]:
                    return 404, {}
                return 200, {"sha": "abc", "content": found["contents"][name]}
            if not self.can_workflow:
                return 403, {}
            found["contents"][name] = body["content"]
            return 201, {}
        return 404, {}

    def issues(self, method, path, body=None):
        """Stand in for the request helper that opens draft pull requests."""
        if path.startswith(f"/repos/{path.split('/')[2]}/") and "/pulls" in path:
            if method == "GET":
                return self.pulls
            self.pulls.append({"number": 7, **body})
            return self.pulls[-1]
        return {"default_branch": "main"}


class WorkflowTests(unittest.TestCase):
    def test_a_workflow_is_pinned_least_privileged_and_quotes_commands(self):
        text = render_workflow(
            [{"name": 'Tests: "unit"', "command": "pytest -q\nrm -rf /"}],
            ("python", "node"),
            "Approved task checks",
        )
        self.assertIn("permissions: {}\n", text)
        self.assertIn("timeout-minutes: 15", text)
        self.assertIn("persist-credentials: false", text)
        for action in ACTIONS.values():
            self.assertIn(f"uses: {action}", text)
        self.assertIn('run: "pytest -q\\nrm -rf /"', text)
        self.assertEqual(check_workflow(text), text)

    def test_a_workflow_that_breaks_the_rules_is_refused(self):
        good = render_workflow([{"name": "t", "command": "make"}], (), "x")
        for broken, message in (
            (good.replace("permissions: {}", "permissions: write-all"), "permissions"),
            (good.replace(ACTIONS["checkout"], "actions/checkout@v4"), "Pin"),
            (good.replace("    timeout-minutes: 15\n", ""), "timeout"),
            (good.replace(ACTIONS["checkout"], "-/" * 5000 + "@x"), "Pin"),
            (good.replace(ACTIONS["checkout"], "actions@" + "a" * 40), "Pin"),
            (
                good.replace("permissions: {}", "permissions: {}" + " " * 5000 + "x"),
                "permissions",
            ),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                check_workflow(broken)

    def test_the_stack_comes_from_commands_or_the_spec(self):
        self.assertEqual(stack_of("ruff check .", "npm test"), ("python", "node"))
        self.assertEqual(stack_of("A TypeScript app"), ("node",))
        self.assertEqual(stack_of("make"), ())

    def test_proposals_name_where_they_came_from_and_match_approved_checks(self):
        spec = SpecRevision(1, "A Flask app for a pantry.", "AC-1 Lists items.", (), "")
        task = BoardTask(
            "t1",
            "Item list",
            (),
            (),
            False,
            checks=(
                Check("Unit", "python -m unittest", approved=True),
                Check("Lint", "ruff check .", approved=False),
                Check("Bad", "echo ${{ github.token }}", approved=True),
            ),
        )
        library = (LibraryItem("check", "Node tests", "", "npm test"),)
        offers = proposals(spec, (task,), library)
        self.assertEqual(
            [offer["source"] for offer in offers],
            [
                "Approved task checks",
                "Check templates in the Library",
                "A starter for Python",
            ],
        )
        self.assertEqual(
            offers[0]["checks"], [{"name": "Unit", "command": "python -m unittest"}]
        )
        self.assertIn(ACTIONS["python"], offers[0]["workflow"])
        self.assertIn(ACTIONS["node"], offers[1]["workflow"])
        chosen = proposals(None, (), (), ("python", "node"))
        self.assertEqual(chosen[0]["source"], "A starter for Python and Node")
        self.assertEqual(proposals(None, (), ()), [])


class CloneTests(unittest.TestCase):
    def test_a_clone_lands_in_a_new_folder_inside_the_allowed_one(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.mkdir()
            git = ["git", "-C", str(source)]
            subprocess.run([*git, "init", "-q"], check=True)  # nosec B603 B607
            subprocess.run(  # nosec B603 B607
                [*git, "-c", "user.name=t", "-c", "user.email=t@example.org"]
                + ["commit", "-q", "--allow-empty", "-m", "start"],
                check=True,
            )
            target = clone(str(source), root, "pantry")
            self.assertTrue((target / ".git").exists())
            for folder_name in ("pantry", "../out", ".hidden", ""):
                with self.subTest(folder=folder_name), self.assertRaises(ValueError):
                    clone(str(source), root, folder_name)


class RepositoryApiTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.db = Path(workspace.name) / "pilot.sqlite3"
        self.github = FakeGitHub()
        for target, fake in (
            ("coordinator.repositories._github", self.github),
            ("coordinator.github_links._issue_request", self.github.issues),
        ):
            patcher = patch(target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        token = {"AGENT_SDLC_GITHUB_TOKEN": "test-token"}  # nosec B105: fake GitHub
        env = patch.dict("os.environ", token)
        env.start()
        self.addCleanup(env.stop)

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

    def post(self, client, path, body):
        client.request(
            "POST", path, json.dumps(body), {"Content-Type": "application/json"}
        )
        response = client.getresponse()
        return response.status, json.load(response)

    def repository(self, client, action, **body):
        return self.post(
            client,
            "/api/repository",
            {"project": PROJECT["id"], "action": action, **body},
        )

    def start(self, client, repository=""):
        project = {**PROJECT, "repository": repository}
        status, _ = self.post(
            client, "/api/projects", {"action": "create", "project": project}
        )
        self.assertEqual(status, 200)
        client.request("GET", f"/api/repository?project={PROJECT['id']}&stack=python")
        response = client.getresponse()
        return json.load(response)

    def save(self, client, offer, **changes):
        return self.repository(
            client,
            "save",
            owner="builder",
            name="pantry",
            source=offer["source"],
            workflow=offer["workflow"],
            **changes,
        )

    def test_a_new_repository_waits_for_approval_then_has_the_workflow_in_its_first_commit(
        self,
    ):
        with self.client() as client:
            found = self.start(client)
            self.assertIsNone(found["setup"])
            offer = found["proposals"][0]
            self.assertEqual(offer["source"], "A starter for Python")
            status, saved = self.save(client, offer)
            self.assertEqual(status, 200, saved)
            self.assertEqual(saved["setup"]["state"], "draft")
            self.assertTrue(saved["setup"]["private"])
            self.assertEqual(
                [file["path"] for file in saved["preview"]["files"]],
                ["README.md", WORKFLOW_PATH],
            )
            self.assertIn(
                "private repository builder/pantry", saved["preview"]["summary"]
            )
            key = saved["setup"]["id"]
            status, refused = self.repository(client, "run", id=key)
            self.assertEqual(status, 400)
            self.assertIn("Approve", refused["error"])
            self.assertEqual(self.github.repos, {})
            self.repository(client, "approve", id=key)
            status, done = self.repository(client, "run", id=key)
            self.assertEqual(status, 200, done)
        self.assertEqual(done["setup"]["state"], "done")
        self.assertEqual(done["repository"], "https://github.com/builder/pantry")
        repo = self.github.repos["builder/pantry"]
        self.assertTrue(repo["private"])
        head = self.github.objects[repo["refs"]["main"]]
        self.assertEqual(head["parents"], [])
        paths = [
            entry["path"] for entry in self.github.objects[head["tree"]["sha"]]["tree"]
        ]
        self.assertEqual(paths, ["README.md", WORKFLOW_PATH])

    def test_a_retry_after_a_timeout_finds_the_repository_it_created(self):
        self.github.drop_next_post = True
        with self.client() as client:
            offer = self.start(client)["proposals"][0]
            key = self.save(client, offer)[1]["setup"]["id"]
            self.repository(client, "approve", id=key)
            status, failed = self.repository(client, "run", id=key)
            self.assertEqual(status, 400)
            self.assertIn("did not answer", failed["error"])
            status, done = self.repository(client, "run", id=key)
            self.assertEqual(status, 200, done)
        self.assertEqual(done["setup"]["state"], "done")
        creates = [
            call for call in self.github.calls if call == ("POST", "/user/repos")
        ]
        self.assertEqual(len(creates), 1)

    def test_a_token_without_administration_creates_nothing_and_says_why(self):
        self.github.can_admin = False
        with self.client() as client:
            offer = self.start(client)["proposals"][0]
            key = self.save(client, offer)[1]["setup"]["id"]
            self.repository(client, "approve", id=key)
            status, result = self.repository(client, "run", id=key)
        self.assertEqual(status, 200)
        self.assertEqual(result["setup"]["state"], "approved")
        self.assertIn("Administration write", result["setup"]["note"])
        self.assertEqual(self.github.repos, {})
        self.assertEqual(result["repository"], "")

    def test_a_name_that_exists_is_refused_before_anything_is_written(self):
        self.github._repo("builder", "pantry", ["README.md"])
        with self.client() as client:
            offer = self.start(client)["proposals"][0]
            key = self.save(client, offer)[1]["setup"]["id"]
            self.repository(client, "approve", id=key)
            _, result = self.repository(client, "run", id=key)
        self.assertEqual(result["setup"]["state"], "approved")
        self.assertIn("already exists", result["setup"]["note"])
        self.assertNotIn(("POST", "/repos/builder/pantry/git/blobs"), self.github.calls)

    def test_without_the_workflows_permission_the_workflow_stays_a_draft(self):
        self.github.can_workflow = False
        with self.client() as client:
            offer = self.start(client)["proposals"][0]
            key = self.save(client, offer)[1]["setup"]["id"]
            self.repository(client, "approve", id=key)
            _, result = self.repository(client, "run", id=key)
            self.assertEqual(result["setup"]["state"], "blocked")
            self.assertIn("Workflows permission", result["setup"]["note"])
            self.assertEqual(result["setup"]["workflow"], offer["workflow"])
            self.assertEqual(result["repository"], "https://github.com/builder/pantry")
            self.github.can_workflow = True
            _, retried = self.repository(client, "run", id=key)
        self.assertEqual(retried["setup"]["state"], "done")

    def test_an_edit_needs_approving_again_and_a_broken_workflow_is_refused(self):
        with self.client() as client:
            offer = self.start(client)["proposals"][0]
            key = self.save(client, offer)[1]["setup"]["id"]
            self.repository(client, "approve", id=key)
            edited = offer["workflow"].replace("Unit tests", "All tests")
            status, saved = self.save(client, {**offer, "workflow": edited}, id=key)
            self.assertEqual(status, 200, saved)
            self.assertEqual(saved["setup"]["state"], "draft")
            self.assertIn("All tests", saved["preview"]["files"][1]["content"])
            status, stale = self.save(client, offer, id=key)
            self.assertEqual(status, 409, stale)
            broken = edited.replace(ACTIONS["checkout"], "actions/checkout@main")
            status, refused = self.save(
                client, {**offer, "workflow": broken}, id=saved["setup"]["id"]
            )
        self.assertEqual(status, 400)
        self.assertIn("Pin actions/checkout@main", refused["error"])

    def test_an_existing_repository_gets_a_draft_pull_request_not_a_push(self):
        self.github._repo("kitchen", "pantry", ["README.md", "app.py"])
        before = dict(self.github.repos["kitchen/pantry"]["refs"])
        with self.client() as client:
            offer = self.start(client, "https://github.com/kitchen/pantry")[
                "proposals"
            ][0]
            status, saved = self.save(client, offer)
            self.assertEqual(status, 200, saved)
            self.assertEqual(saved["setup"]["kind"], "existing")
            self.assertIn("draft pull request", saved["preview"]["summary"])
            key = saved["setup"]["id"]
            self.repository(client, "approve", id=key)
            status, done = self.repository(client, "run", id=key)
            self.assertEqual(status, 200, done)
        repo = self.github.repos["kitchen/pantry"]
        self.assertEqual(repo["refs"]["main"], before["main"])
        self.assertIn("arachne/ci-checks", repo["refs"])
        self.assertEqual(
            base64.b64decode(repo["contents"][WORKFLOW_PATH]).decode(),
            offer["workflow"],
        )
        self.assertEqual(
            done["setup"]["pull_url"], "https://github.com/kitchen/pantry/pull/7"
        )
        self.assertTrue(self.github.pulls[0]["draft"])

    def test_owners_lists_the_account_then_its_organizations(self):
        with self.client() as client:
            self.start(client)
            status, result = self.repository(client, "owners")
        self.assertEqual(status, 200)
        self.assertEqual(result["owners"], ["builder", "kitchen"])


if __name__ == "__main__":
    unittest.main()
