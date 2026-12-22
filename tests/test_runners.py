import json
import os
import sys
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from coordinator.runners import (
    QUESTION_FILE,
    ClaudeCodeRunner,
    ClineRunner,
    CodexRunner,
    Limits,
    RunRequest,
    ScriptedRunner,
    Usage,
    _usage,
    runner_environment,
    take_question,
)
from coordinator.slots import process_alive

SESSION_ID = "b1953cca-a75c-4bbb-b2d7-617633864639"
CLINE_ID = "conv_1797907726730_jowmxx5"
CLINE_FIXTURE = """\
import json, os, sys
from pathlib import Path
if {"OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN", "UNLISTED_TOKEN"} & set(os.environ):
    sys.exit(4)
if sys.argv[1:] == ["--version"]:
    print("cline fixture 1")
    sys.exit(0)
if sys.argv[1:] != ["--json", "--verbose", "Follow the task brief on standard input."]:
    sys.exit(2)
if sys.stdin.read() != Path("brief.txt").read_text(encoding="utf-8"):
    sys.exit(3)
def emit(**event):
    print(json.dumps(event), flush=True)
emit(type="agent_event", event={"type": "iteration_start", "conversationId": "conv_1797907726730_jowmxx5", "parentAgentId": None})
emit(type="agent_event", event={"type": "iteration_end", "text": "private contents"})
reason = "completed" if Path("exit.txt").read_text(encoding="utf-8") == "0" else "error"
emit(type="run_result", finishReason=reason, usage={"inputTokens": 7, "outputTokens": 3})
"""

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


BUDGET_CLI = """\
import json, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.0 (fixture)")
    sys.exit(0)
if sys.argv[sys.argv.index("--max-budget-usd") + 1] != "0.5":
    sys.exit(2)
session = "b1953cca-a75c-4bbb-b2d7-617633864639"
print(json.dumps({"type": "system", "subtype": "init", "session_id": session}))
print(json.dumps({"type": "result", "subtype": "error_max_budget_usd",
    "is_error": True, "total_cost_usd": 0.51,
    "usage": {"input_tokens": 0, "output_tokens": 0}}))
sys.exit(1)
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
        cline_fixture = root / "cline_fixture.py"
        cline_fixture.write_text(CLINE_FIXTURE, encoding="utf-8")
        self.cline = ClineRunner((sys.executable, str(cline_fixture)))

    def test_lifecycle_contract(self):
        for runner in (self.scripted, self.codex, self.claude, self.cline):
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
            for runner in (self.codex, self.claude, self.cline):
                self.assertTrue(runner.describe().available)
                events = list(runner.start(self.request).events())
                self.assertEqual(events[-1].kind, "succeeded")
        found = (login / "found.txt").read_text(encoding="utf-8")
        self.assertEqual(found.splitlines(), [str(Path.home()), str(login)])

    def run_script(self, body, **limits):
        script = self.request.worktree.parent / "limited.py"
        start = json.dumps({"type": "thread.started", "thread_id": SESSION_ID})
        script.write_text(
            f"import subprocess, sys, time\nprint({start!r}, flush=True)\n{body}",
            encoding="utf-8",
        )
        runner = CodexRunner((sys.executable, str(script)))
        request = replace(self.request, limits=Limits(**limits))
        session = runner.start(request)
        return session, list(session.events())

    def test_a_silent_run_is_stopped_with_the_commands_it_started(self):
        child = (
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])"
        )
        body = f"child = {child}\nopen('child.txt', 'w').write(str(child.pid))\n"
        session, events = self.run_script(f"{body}time.sleep(60)", quiet_minutes=0.03)
        self.assertEqual(events[-1].kind, "stopped")
        self.assertIn("without output", events[-1].message)
        self.assertIsNotNone(session.process.poll())
        child = int((self.request.worktree / "child.txt").read_text(encoding="utf-8"))
        for _ in range(100):
            if not process_alive(child):
                break
            time.sleep(0.05)
        self.assertFalse(process_alive(child))

    def test_a_busy_run_is_stopped_at_its_time_limit(self):
        body = "while True:\n    print('{}', flush=True)\n    time.sleep(0.05)"
        _, events = self.run_script(body, minutes=0.03)
        self.assertEqual(events[-1].kind, "stopped")
        self.assertIn("minute limit", events[-1].message)

    def test_reported_usage_is_kept_and_missing_usage_stays_unknown(self):
        done = {"type": "turn.completed", "usage": {"input_tokens": 9}}
        _, events = self.run_script(f"print({json.dumps(done)!r})")
        self.assertEqual(events[-1].usage, Usage(None, 9, None))
        self.assertIsNone(events[0].usage)
        self.assertEqual(_usage({"total_cost_usd": True, "usage": 1}), Usage())
        cached = {"input_tokens": 1, "cache_read_input_tokens": 5, "output_tokens": 2}
        spent = {"total_cost_usd": 0.25, "usage": cached}
        self.assertEqual(_usage(spent), Usage(0.25, 6, 2))

    def test_claude_code_enforces_the_spend_limit(self):
        script = self.request.worktree.parent / "budget.py"
        script.write_text(BUDGET_CLI, encoding="utf-8")
        runner = ClaudeCodeRunner((sys.executable, str(script)))
        self.assertTrue(runner.describe().spend_limit)
        self.assertFalse(self.codex.describe().spend_limit)
        request = replace(self.request, limits=Limits(dollars=0.5))
        event = list(runner.start(request).events())[-1]
        self.assertEqual(event.kind, "stopped")
        self.assertEqual(event.message, "Stopped at the $0.5 spend limit.")
        self.assertEqual(event.usage, Usage(0.51))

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

    def test_cline_reports_failure_and_withholds_unverified_controls(self):
        info = self.cline.describe()
        self.assertFalse(info.stop or info.resume)
        with self.assertRaisesRegex(ValueError, "Resuming"):
            self.cline.start(self.request, resume=CLINE_ID)
        self.exit_code.write_text("1", encoding="utf-8")
        session = self.cline.start(self.request)
        with self.assertRaisesRegex(ValueError, "Stopping"):
            session.stop()
        events = list(session.events())
        self.assertEqual(events[0].native_session, CLINE_ID)
        self.assertEqual(events[-1].kind, "failed")
        self.assertEqual(events[-1].usage, Usage(None, 7, 3))

    def test_cline_advertises_only_verified_stop(self):
        with patch("coordinator.runners._version", return_value="3.0.77"):
            with patch("sys.platform", "win32"):
                info = self.cline.describe()
                self.assertTrue(info.stop)
                self.assertFalse(info.resume)
            with patch("sys.platform", "darwin"):
                self.assertFalse(self.cline.describe().stop)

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


class QuestionTests(unittest.TestCase):
    def test_only_a_well_formed_question_file_is_accepted(self):
        good = {"question": "Which?", "recommendation": "A", "options": ["A", "B"]}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / QUESTION_FILE
            self.assertIsNone(take_question(root))
            for bad in (
                [],
                {**good, "options": []},
                {**good, "options": "A"},
                {**good, "options": ["A"] * 5},
                {**good, "question": " "},
                {**good, "question": "x" * 2_001},
                {**good, "evidence": [1]},
                {**good, "recommendation": "x" * 70_000},
                {"question": "Which?"},
            ):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.subTest(str(bad)[:60]), self.assertRaises(ValueError):
                    take_question(root)
            path.write_text(json.dumps(good), encoding="utf-8")
            self.assertEqual(take_question(root).options, ("A", "B"))
            self.assertFalse(path.exists())

    @unittest.skipIf(sys.platform == "win32", "Symlinks need extra rights on Windows.")
    def test_a_linked_question_file_is_refused(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / QUESTION_FILE).symlink_to(root / "missing.json")
            with self.assertRaises(ValueError):
                take_question(root)
