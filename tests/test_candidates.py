import subprocess  # nosec B404: Tests use a disposable Git repository.
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from coordinator.candidates import SECRET_FILE, _origin, collect, publish
from coordinator.github_links import GitHubLink, PublishRejected, open_draft_pull
from coordinator.store import Attempt, BoardTask
from coordinator.worktrees import allocate_worktree

ISSUE = "https://github.com/team/app/issues/12"
TOKEN = dict.fromkeys(("AGENT_SDLC_GITHUB_TOKEN",), "test-placeholder")


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repository = self.root / "app"
        self.repository.mkdir()
        self.git(self.repository, "init")
        self.git(self.repository, "config", "user.name", "Test")
        self.git(self.repository, "config", "user.email", "test@example.invalid")
        (self.repository / "old.py").write_text("old", encoding="utf-8")
        self.git(self.repository, "add", ".")
        self.git(self.repository, "commit", "--no-gpg-sign", "-m", "Start")
        starting = self.git(self.repository, "rev-parse", "HEAD")
        key = uuid4()
        root = self.root / "attempts"
        self.worktree = allocate_worktree(self.repository, root, key, starting)
        self.attempt = Attempt(
            str(key),
            "t",
            "",
            "succeeded",
            worktree=str(self.worktree),
            starting_commit=starting,
        )
        link = GitHubLink("issue", ISSUE, "open")
        self.task = BoardTask("t", "Add: a Map!", (), (), False, github_links=(link,))

    def git(self, directory, *args):
        result = subprocess.run(  # nosec B603, B607: Test owns all Git arguments.
            ["git", *args], cwd=directory, check=True, text=True, capture_output=True
        )
        return result.stdout.strip()

    def write(self, name, text="new"):
        path = self.worktree / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_changes_become_one_commit_on_a_branch_linked_to_the_issue(self):
        self.assertEqual(collect(self.task, self.attempt).outcome, "no changes")
        self.write("map.py")
        self.write("old.py", "edited")
        result = collect(self.task, self.attempt)
        self.assertEqual(result.outcome, "candidate")
        self.assertEqual(result.files, ("added map.py", "changed old.py"))
        name = f"arachne/issue-12-add-a-map-{self.attempt.id[:8]}"
        self.assertEqual(result.branch, name)
        self.assertEqual(self.git(self.repository, "rev-parse", name), result.commit)
        history = f"{self.attempt.starting_commit}..{name}"
        self.assertEqual(self.git(self.repository, "rev-list", "--count", history), "1")
        self.assertIn(
            ISSUE, self.git(self.repository, "log", "-1", "--format=%B", name)
        )
        self.assertEqual(collect(self.task, self.attempt), result)

    def test_commits_made_by_the_runner_are_kept(self):
        self.write("map.py")
        self.git(self.worktree, "add", ".")
        self.git(self.worktree, "commit", "--no-gpg-sign", "-m", "Runner commit")
        kept = self.git(self.worktree, "rev-parse", "HEAD")
        self.assertEqual(collect(self.task, self.attempt).commit, kept)
        self.write("more.py")
        result = collect(self.task, self.attempt)
        parent = self.git(self.repository, "rev-parse", f"{result.commit}^")
        self.assertEqual(parent, kept)

    def test_files_that_look_secret_stop_the_commit_until_approved(self):
        self.write("map.py")
        self.write(".env")
        self.write("config/site.pem")
        held = collect(self.task, self.attempt)
        self.assertEqual(held.outcome, "held")
        self.assertEqual(held.files, (".env", "config/site.pem"))
        head = self.git(self.worktree, "rev-parse", "HEAD")
        self.assertEqual(head, self.attempt.starting_commit)
        self.assertEqual(collect(self.task, self.attempt, (".env",)).outcome, "held")
        result = collect(self.task, self.attempt, held.files)
        self.assertEqual(result.outcome, "candidate")

    def test_a_secret_the_runner_committed_and_removed_still_stops_it(self):
        self.write(".env")
        self.git(self.worktree, "add", ".")
        self.git(self.worktree, "commit", "--no-gpg-sign", "-m", "Add")
        self.git(self.worktree, "rm", ".env")
        self.write("map.py")
        self.assertEqual(collect(self.task, self.attempt).files, (".env",))

    def test_secret_names(self):
        for name in (".env.local", "a/id_rsa", "secrets/x.txt", "aws-credentials.json"):
            self.assertRegex(name, SECRET_FILE)
        for name in (".env.example", "environment.py", "monkey.py", "keys.md"):
            self.assertNotRegex(name, SECRET_FILE)

    def test_publishing_pushes_the_exact_commit_and_opens_one_draft(self):
        self.write("map.py")
        result = collect(self.task, self.attempt)
        remote = self.root / "remote.git"
        self.git(self.root, "init", "--bare", str(remote))
        self.git(self.repository, "remote", "add", "origin", str(remote))
        with self.assertRaisesRegex(ValueError, "not a GitHub repository"):
            _origin(self.repository)
        with (
            patch.dict("os.environ", dict.fromkeys(TOKEN, "")),
            self.assertRaises(PublishRejected),
        ):
            publish(self.repository, self.task, result)
        self.assertEqual(self.git(remote, "branch", "--list"), "")
        opened = []

        def github(method, path, data=None):
            if method == "POST":
                opened.append({"number": 7, **data})
                raise TimeoutError("GitHub opened it before timing out.")
            return opened if "/pulls?" in path else {"default_branch": "trunk"}

        with (
            patch.dict("os.environ", TOKEN),
            patch("coordinator.candidates._origin", return_value="team/app"),
            patch("coordinator.github_links._issue_request", side_effect=github),
        ):
            with self.assertRaisesRegex(ValueError, "did not confirm"):
                publish(self.repository, self.task, result)
            url = publish(self.repository, self.task, result)
        self.assertEqual(url, "https://github.com/team/app/pull/7")
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0]["draft"])
        self.assertEqual(opened[0]["base"], "trunk")
        self.assertIn(f"Refs {ISSUE}", opened[0]["body"])
        self.assertEqual(self.git(remote, "rev-parse", result.branch), result.commit)

    def test_only_github_origins_are_accepted(self):
        for url in (
            "https://github.com/team/app.git",
            "https://user@github.com/team/app",
            "git@github.com:team/app.git",
            "ssh://git@github.com/team/app.git",
        ):
            with patch("coordinator.candidates.git", return_value=url):
                self.assertEqual(_origin(self.repository), "team/app")
        with (
            patch(
                "coordinator.candidates.git",
                return_value="https://evil.example/github.com/a/b",
            ),
            self.assertRaises(ValueError),
        ):
            _origin(self.repository)

    def test_a_rejected_pull_request_explains_why(self):
        def reject(method, path, data=None):
            if method == "POST":
                raise PublishRejected("GitHub rejected the request (HTTP 403).")
            return [] if "/pulls?" in path else {"default_branch": "main"}

        with (
            patch("coordinator.github_links._issue_request", side_effect=reject),
            self.assertRaisesRegex(PublishRejected, "403"),
        ):
            open_draft_pull("team/app", "branch", "Title", "Body")
