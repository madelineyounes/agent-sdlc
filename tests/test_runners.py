import json
import os
import shutil
import stat
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from unittest.mock import patch
from uuid import uuid4

from coordinator.runners import (
    QUESTION_FILE,
    ClaudeCodeRunner,
    ClineRunner,
    CodexRunner,
    Limits,
    OpenCodeRunner,
    RunRequest,
    ScriptedRunner,
    Usage,
    _usage,
    runner_environment,
    take_question,
)
from coordinator.slots import process_alive
from coordinator.worktrees import allocate_worktree, git

SESSION_ID = "b1953cca-a75c-4bbb-b2d7-617633864639"
CLINE_ID = "conv_1797907726730_jowmxx5"
OPENCODE_ID = "ses_d5ab7b9b4ffeMiE7Z3NjqkbzgQ"
OPENCODE_FIXTURE = """\
import json, os, sys
from pathlib import Path
if {"OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN", "AGENT_SDLC_UNSLOTH_API_KEY", "UNLISTED_TOKEN"} & set(os.environ):
    sys.exit(4)
if sys.argv[1:] == ["--version"]:
    print("1.19.6")
    sys.exit(0)
config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
provider, = config["enabled_providers"]
assert provider in ("ollama", "unsloth")
model = "qwen3.5:9b" if provider == "ollama" else "unsloth/qwen3-coder"
if sys.argv[1:] != ["run", "--pure", "--format", "json", "--model", f"{provider}/{model}"]:
    sys.exit(2)
if sys.stdin.read() != Path("brief.txt").read_text(encoding="utf-8"):
    sys.exit(3)
assert config["model"] == f"{provider}/{model}"
assert list(config["provider"]) == [provider]
assert config["provider"][provider]["options"]["baseURL"] == "http://127.0.0.1:12345/v1"
assert config["provider"][provider]["models"][model]["limit"] == {"context": 32768, "output": 16384}
assert "unsloth-test-key" not in os.environ["OPENCODE_CONFIG_CONTENT"]
if provider == "unsloth":
    assert config["provider"][provider]["options"]["apiKey"] == "{env:UNSLOTH_API_KEY}"
    assert os.environ["UNSLOTH_API_KEY"] == "unsloth-test-key"
else:
    assert "UNSLOTH_API_KEY" not in os.environ
assert os.environ["OPENCODE_DISABLE_PROJECT_CONFIG"] == "true"
def emit(kind, **part):
    print(json.dumps({"type": kind, "sessionID": "ses_d5ab7b9b4ffeMiE7Z3NjqkbzgQ", "part": part}), flush=True)
emit("step_start")
emit("tool_use", text="private contents")
emit("step_finish", reason="tool-calls", cost=0, tokens={"input": 7, "output": 3})
emit("step_start")
emit("text", text="private contents")
reason = Path("exit.txt").read_text(encoding="utf-8")
if reason == "error":
    emit("error", message="private contents")
else:
    emit("step_finish", reason="stop" if reason == "0" else "length", cost=0, tokens={"input": 9, "output": 4})
"""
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
reasons = {"0": "completed", "2": "aborted"}
reason = reasons.get(Path("exit.txt").read_text(encoding="utf-8"), "error")
emit(type="run_result", finishReason=reason, usage={"inputTokens": 7, "outputTokens": 3})
"""


def assert_lifecycle(test, events, attempt):
    test.assertEqual(events[0].kind, "started")
    test.assertIn("progress", [event.kind for event in events])
    test.assertEqual(events[-1].kind, "succeeded")
    native_session = events[0].native_session
    test.assertTrue(native_session)
    for event in events:
        test.assertEqual(event.version, 1)
        test.assertEqual(event.attempt, attempt)
        test.assertEqual(event.native_session, native_session)
        test.assertNotIn("private contents", event.message)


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
                assert_lifecycle(self, events, self.request.attempt)

    def test_opencode_local_route_and_terminal_status(self):
        fixture = self.request.worktree.parent / "opencode_fixture.py"
        fixture.write_text(OPENCODE_FIXTURE, encoding="utf-8")
        runner = OpenCodeRunner((sys.executable, str(fixture)))
        request = replace(
            self.request,
            model="qwen3.5:9b",
            local=True,
            provider="ollama",
            address="http://127.0.0.1:12345",
        )
        self.assertTrue(runner.describe().available)
        self.assertFalse(runner.describe().resume)
        self.assertFalse(runner.describe().stop)
        with patch(
            "coordinator.runners.installed_models", return_value={request.model}
        ) as models:
            events = list(runner.start(request).events())
            assert_lifecycle(self, events, request.attempt)
            self.assertEqual(events[0].native_session, OPENCODE_ID)
            self.assertEqual(events[-1].usage, Usage(0, 16, 7))
            models.assert_called_with("ollama", request.address)
            for reason in ("error", "length"):
                self.exit_code.write_text(reason, encoding="utf-8")
                events = list(runner.start(request).events())
                self.assertEqual(events[-1].kind, "failed")
                self.assertNotIn("private contents", events[-1].message)
        with self.assertRaisesRegex(ValueError, "configure an Ollama or Unsloth model"):
            runner.start(self.request)
        with self.assertRaisesRegex(ValueError, "http address on this computer"):
            runner.start(replace(request, address="http://example.com:12345"))
        with (
            patch("coordinator.runners.installed_models", return_value=set()),
            self.assertRaisesRegex(ValueError, "installed local"),
        ):
            runner.start(request)

    def test_opencode_unsloth_route_keeps_key_in_child_environment(self):
        fixture = self.request.worktree.parent / "opencode_fixture.py"
        fixture.write_text(OPENCODE_FIXTURE, encoding="utf-8")
        runner = OpenCodeRunner((sys.executable, str(fixture)))
        request = replace(
            self.request,
            model="unsloth/qwen3-coder",
            local=True,
            provider="unsloth",
            address="http://127.0.0.1:12345",
        )
        key = {"AGENT_SDLC_UNSLOTH_API_KEY": "unsloth-test-key"}  # nosec B105: fake
        with (
            patch.dict(os.environ, key),
            patch(
                "coordinator.runners.installed_models", return_value={request.model}
            ) as models,
        ):
            events = list(runner.start(request).events())
            assert_lifecycle(self, events, request.attempt)
            models.assert_called_with("unsloth", request.address)
            self.assertEqual(events[-1].usage, Usage(0, 16, 7))
            self.assertNotIn("unsloth-test-key", repr(events))
            ollama = replace(request, model="qwen3.5:9b", provider="ollama")
            models.return_value = {ollama.model}
            assert_lifecycle(self, list(runner.start(ollama).events()), request.attempt)

    def test_codex_local_route_pins_ollama_and_its_endpoint(self):
        request = replace(self.request, model="qwen3.5:9b", local=True)
        with (
            patch.dict(
                "os.environ", {"AGENT_SDLC_OLLAMA_URL": "http://127.0.0.1:12345"}
            ),
            patch("coordinator.runners._launch") as launch,
        ):
            self.codex.start(request)
        args, _, _ = launch.call_args.args
        self.assertEqual(
            args[-6:],
            ["--oss", "--local-provider", "ollama", "--model", "qwen3.5:9b", "-"],
        )
        self.assertEqual(
            launch.call_args.kwargs["overrides"],
            {"CODEX_OSS_BASE_URL": "http://127.0.0.1:12345/v1"},
        )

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
            f"import subprocess, sys, time\n"
            f"if sys.argv[1:] == ['--version']:\n    print('codex fixture 1')\n    sys.exit(0)\n"
            f"print({start!r}, flush=True)\n{body}",
            encoding="utf-8",
        )
        runner = CodexRunner((sys.executable, str(script)))
        request = replace(self.request, limits=Limits(**limits))
        session = runner.start(request)
        return session, list(session.events())

    def test_codex_reaches_a_local_model_only_through_the_chosen_server(self):
        record = (
            "import os\n"
            "names = ('UNSLOTH_API_KEY', 'AGENT_SDLC_UNSLOTH_API_KEY',"
            " 'CODEX_OSS_BASE_URL')\n"
            "seen = {name: os.environ.get(name) for name in names}\n"
            "open('seen.json', 'w').write(json.dumps([sys.argv[1:], seen]))\n"
            "print(json.dumps({'type': 'turn.completed'}))\n"
        )
        script = self.request.worktree.parent / "record.py"
        start = json.dumps({"type": "thread.started", "thread_id": SESSION_ID})
        script.write_text(
            f"import json, sys\n"
            f"if sys.argv[1:] == ['--version']:\n    print('codex fixture 1')\n"
            f"    sys.exit(0)\nprint({start!r}, flush=True)\n{record}",
            encoding="utf-8",
        )
        runner = CodexRunner((sys.executable, str(script)))
        seen = self.request.worktree / "seen.json"
        key = {"AGENT_SDLC_UNSLOTH_API_KEY": "unsloth-test-key"}  # nosec B105: fake
        unsloth = replace(
            self.request,
            model="qwen3",
            local=True,
            provider="unsloth",
            address="http://127.0.0.1:8888",
        )
        with patch.dict("os.environ", key):
            events = list(runner.start(unsloth).events())
        self.assertEqual(events[-1].kind, "succeeded")
        args, env = json.loads(seen.read_text(encoding="utf-8"))
        self.assertNotIn("--oss", args)
        self.assertIn('model_provider="unsloth"', args)
        provider = next(arg for arg in args if arg.startswith("model_providers."))
        self.assertIn('base_url="http://127.0.0.1:8888/v1"', provider)
        self.assertIn('env_key="UNSLOTH_API_KEY"', provider)
        self.assertNotIn("unsloth-test-key", " ".join(args))
        # Only the runner sees the key, under the name Codex reads, and no other.
        self.assertEqual(env["UNSLOTH_API_KEY"], "unsloth-test-key")
        self.assertIsNone(env["AGENT_SDLC_UNSLOTH_API_KEY"])
        self.assertIsNone(env["CODEX_OSS_BASE_URL"])

        ollama = replace(unsloth, provider="ollama", address="http://127.0.0.1:11500")
        with patch.dict("os.environ", key):
            list(runner.start(ollama).events())
        args, env = json.loads(seen.read_text(encoding="utf-8"))
        self.assertIn("--oss", args)
        self.assertEqual(env["CODEX_OSS_BASE_URL"], "http://127.0.0.1:11500/v1")
        self.assertIsNone(env["UNSLOTH_API_KEY"])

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

    def test_cline_giving_up_is_a_failure_not_a_stop(self):
        self.exit_code.write_text("2", encoding="utf-8")
        events = list(self.cline.start(self.request).events())
        self.assertEqual(events[-1].kind, "failed")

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


@unittest.skipUnless(os.environ.get("ARACHNE_LIVE_CODEX"), "Opt-in live Codex test")
class LiveCodexTests(unittest.TestCase):
    def test_lifecycle_contract(self):
        root = Path(gettempdir()) / f"arachne-live-codex-{uuid4()}"
        root.mkdir()

        def remove_readonly(function, path, error):
            if not isinstance(error, PermissionError):
                raise error
            os.chmod(path, stat.S_IWRITE)
            function(path)

        self.addCleanup(shutil.rmtree, root, onexc=remove_readonly)
        source = root / "source"
        source.mkdir()
        git(source, "init")
        git(
            source,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--allow-empty",
            "-m",
            "Test",
        )
        worktree = allocate_worktree(
            source,
            root / "assigned worktrees",
            uuid4(),
            git(source, "rev-parse", "HEAD"),
        )
        runner = CodexRunner((os.environ["ARACHNE_LIVE_CODEX"],))
        info = runner.describe()
        print(info, flush=True)
        self.assertTrue(info.available and info.stop and info.resume)
        request = RunRequest(
            "live-start",
            worktree,
            "Create marker.txt containing exactly arachne-live-start and finish.",
            limits=Limits(minutes=3, quiet_minutes=1),
        )
        events = list(runner.start(request).events())
        assert_lifecycle(self, events, request.attempt)
        self.assertEqual(
            (worktree / "marker.txt").read_text().strip(), "arachne-live-start"
        )
        print(f"Started {events[0].native_session}; {len(events)} events", flush=True)
        resumed = replace(
            request,
            attempt="live-resume",
            brief="Read marker.txt and copy its content to resumed.txt, then finish.",
        )
        continued = list(
            runner.start(resumed, resume=events[0].native_session).events()
        )
        assert_lifecycle(self, continued, resumed.attempt)
        self.assertEqual(continued[0].native_session, events[0].native_session)
        self.assertEqual(
            (worktree / "resumed.txt").read_text().strip(), "arachne-live-start"
        )
        print(
            f"Resumed {continued[0].native_session}; {len(continued)} events",
            flush=True,
        )

        waiting = replace(
            request,
            attempt="live-stop",
            brief=(
                "Run one PowerShell command that writes its own $PID to stop-ready.txt "
                "and then runs Start-Sleep -Seconds 90. Do not start a background job."
            ),
        )
        session = runner.start(waiting)
        self.addCleanup(session.close)
        ready = worktree / "stop-ready.txt"
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(lambda: list(session.events()))
            try:
                deadline = time.monotonic() + 60
                while (
                    not ready.exists()
                    and not future.done()
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.1)
                self.assertTrue(ready.exists(), "Codex did not start the long command")
                child = int(ready.read_text().strip())
                self.assertTrue(process_alive(child))
                session.stop()
                stopped = future.result(timeout=15)
                self.assertEqual(stopped[-1].kind, "stopped")
                self.assertIsNotNone(session.process.poll())
                self.assertFalse(process_alive(child))
                print(
                    f"Stopped runner {session.process.pid} and child {child}",
                    flush=True,
                )
            finally:
                session.close()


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
            good.update(
                costs=["one day", "two days"],
                example="Try A",
                confidence="high",
                diffs=[{"option": "A", "file": "a.txt", "diff": "+hello"}],
            )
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
