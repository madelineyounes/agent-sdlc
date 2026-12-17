import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from coordinator.runners import (
    ClaudeCodeRunner,
    CodexRunner,
    RunRequest,
    ScriptedRunner,
    runner_environment,
)

SESSION_ID = "b1953cca-a75c-4bbb-b2d7-617633864639"
CODEX_FIXTURE = """\
import json
import os
import sys
from pathlib import Path

if {"OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN", "UNLISTED_TOKEN"} & set(os.environ):
    sys.exit(4)
if "CODEX_HOME" in os.environ:
    found = f"{Path.home()}\\n{os.environ['CODEX_HOME']}"
    Path(os.environ["CODEX_HOME"], "found.txt").write_text(found, encoding="utf-8")
if sys.argv[1:] == ["--version"]:
    print("codex fixture 1")
    sys.exit(0)
if sys.argv[1:] != ["-a", "never", "exec", "--json", "--sandbox", "workspace-write", "-"]:
    sys.exit(2)
if sys.stdin.read() != Path("brief.txt").read_text(encoding="utf-8"):
    sys.exit(3)
print(json.dumps({"type": "thread.started", "thread_id": "b1953cca-a75c-4bbb-b2d7-617633864639"}))
print(json.dumps({"type": "item.completed", "item": {"command": "private contents"}}))
print(json.dumps({"type": "turn.completed"}))
sys.exit(int(Path("exit.txt").read_text(encoding="utf-8")))
"""

CLAUDE_FIXTURE = """\
import json
import os
import subprocess
import sys
import time
from pathlib import Path

if {"OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN"} & set(os.environ):
    sys.exit(4)
if sys.argv[1:] == ["--version"]:
    print("2.1.0 (Claude Code)")
    sys.exit(0)
flags = ["--print", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits"]
session = "b1953cca-a75c-4bbb-b2d7-617633864639"
if sys.argv[1:] not in (flags, [*flags, "--resume", session]):
    sys.exit(2)
if sys.stdin.read() != Path("brief.txt").read_text(encoding="utf-8"):
    sys.exit(3)
def emit(**event):
    print(json.dumps({"session_id": session, **event}), flush=True)
emit(type="system", subtype="init")
if Path("hang.txt").exists():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path("child.txt").write_text(str(child.pid), encoding="utf-8")
    emit(type="assistant", message={"content": "private contents"})
    time.sleep(60)
emit(type="rate_limit_event")
emit(type="assistant", message={"content": "private contents"})
failed = Path("exit.txt").read_text(encoding="utf-8") != "0"
emit(type="result", subtype="success", is_error=failed, result="private contents")
"""


class RunnerTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        worktree = root / "assigned worktree"
        worktree.mkdir()
        brief = "Inspect the assigned worktree."
        (worktree / "brief.txt").write_text(brief, encoding="utf-8")
        self.exit_code = worktree / "exit.txt"
        self.exit_code.write_text("0", encoding="utf-8")
        fixture = root / "fixture.py"
        fixture.write_text(CODEX_FIXTURE, encoding="utf-8")
        self.request = RunRequest("attempt-1", worktree, brief)
        self.scripted = ScriptedRunner()
        self.codex = CodexRunner((sys.executable, str(fixture)))
        claude_fixture = root / "claude_fixture.py"
        claude_fixture.write_text(CLAUDE_FIXTURE, encoding="utf-8")
        self.claude = ClaudeCodeRunner((sys.executable, str(claude_fixture)))

    def test_lifecycle_contract(self):
        for runner in (self.scripted, self.codex, self.claude):
            with self.subTest(runner=runner.describe().name):
                self.assertTrue(runner.describe().available)
                events = list(runner.start(self.request).events())
                self.assertEqual(
                    [e.kind for e in events], ["started", "progress", "succeeded"]
                )
                native_session = events[0].native_session
                self.assertTrue(native_session)
                for event in events:
                    self.assertEqual(event.version, 1)
                    self.assertEqual(event.attempt, self.request.attempt)
                    self.assertEqual(event.native_session, native_session)
                    self.assertNotIn("private contents", event.message)

    def test_a_runner_sees_its_own_login_but_no_coordinator_credentials(self):
        names = ("OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN", "UNLISTED_TOKEN")
        coordinator = dict.fromkeys((*names, "CODEX_API_KEY"), "test-placeholder")
        login = self.request.worktree.parent / "codex login"
        login.mkdir()
        with patch.dict("os.environ", {**coordinator, "CODEX_HOME": str(login)}):
            self.assertNotIn("CODEX_API_KEY", runner_environment())
            self.assertIn("CODEX_API_KEY", runner_environment(*CodexRunner.environment))
            for runner in (self.codex, self.claude):
                self.assertTrue(runner.describe().available)
                events = list(runner.start(self.request).events())
                self.assertEqual(events[-1].kind, "succeeded")
        found = (login / "found.txt").read_text(encoding="utf-8")
        self.assertEqual(found.splitlines(), [str(Path.home()), str(login)])

    def test_scripted_stop_and_same_worktree_resume(self):
        info = self.scripted.describe()
        self.assertTrue(info.stop and info.resume)
        session = self.scripted.start(self.request)
        stream = session.events()
        native_session = next(stream).native_session
        session.stop()
        self.assertEqual([e.kind for e in stream], ["stopped"])
        resumed = RunRequest("attempt-2", self.request.worktree, self.request.brief)
        events = list(self.scripted.start(resumed, resume=native_session).events())
        self.assertEqual(events[0].attempt, "attempt-2")
        self.assertEqual(events[0].native_session, native_session)
        other_tree = RunRequest("attempt-3", self.request.worktree.parent, "")
        with self.assertRaisesRegex(ValueError, "another worktree"):
            self.scripted.start(other_tree, resume=native_session)

    def test_codex_reports_failure_and_withholds_unverified_controls(self):
        info = self.codex.describe()
        self.assertEqual(info.version, "codex fixture 1")
        self.assertFalse(info.stop or info.resume)
        with self.assertRaisesRegex(ValueError, "Resuming"):
            self.codex.start(self.request, resume=SESSION_ID)
        self.exit_code.write_text("1", encoding="utf-8")
        session = self.codex.start(self.request)
        with self.assertRaisesRegex(ValueError, "Stopping"):
            session.stop()
        events = list(session.events())
        self.assertEqual(events[0].native_session, SESSION_ID)
        self.assertEqual(events[-1].kind, "failed")

    @unittest.skipIf(sys.platform == "win32", "Claude Code stop uses process groups")
    def test_claude_stops_its_commands_and_resumes_on_a_verified_install(self):
        hang = self.request.worktree / "hang.txt"
        hang.touch()
        with patch("sys.platform", "darwin"):
            session = self.claude.start(self.request)
            stream = session.events()
            self.assertEqual(next(stream).kind, "started")
            self.assertEqual(next(stream).kind, "progress")
            session.stop()
            self.assertEqual([event.kind for event in stream], ["stopped"])
            child = int((self.request.worktree / "child.txt").read_text())
            deadline = time.monotonic() + 10
            with self.assertRaises(ProcessLookupError):
                while time.monotonic() < deadline:
                    os.kill(child, 0)
                    time.sleep(0.05)
            hang.unlink()
            events = list(self.claude.start(self.request, resume=SESSION_ID).events())
            self.assertEqual(events[0].native_session, SESSION_ID)
            self.assertEqual(events[-1].kind, "succeeded")

    def test_claude_reports_failure_and_withholds_unverified_controls(self):
        self.exit_code.write_text("1", encoding="utf-8")
        with patch("sys.platform", "unverified"):
            info = self.claude.describe()
            self.assertFalse(info.stop or info.resume)
            with self.assertRaisesRegex(ValueError, "Resuming"):
                self.claude.start(self.request, resume=SESSION_ID)
            session = self.claude.start(self.request)
            with self.assertRaisesRegex(ValueError, "Stopping"):
                session.stop()
        self.assertEqual(list(session.events())[-1].kind, "failed")
