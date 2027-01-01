"""Exercise the ACP runner lifecycle with a scripted or real local model."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import signal
import subprocess  # nosec B404: Launch the caller's native Cline executable.
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch
from urllib.request import Request, urlopen
from uuid import uuid4

from check import Client, ScriptedModel, models

from coordinator.routing import installed_models
from coordinator.runners import RunnerEvent, end_process, runner_environment
from coordinator.slots import process_alive
from coordinator.worktrees import allocate_worktree, git
from tests.test_runners import assert_lifecycle

SENTINELS = ("OPENAI_API_KEY", "AGENT_SDLC_GITHUB_TOKEN", "UNLISTED_TOKEN")
START = (
    'python -c "from pathlib import Path; import os; '
    f"assert not set({list(SENTINELS)!r}) & set(os.environ); "
    "Path('marker.txt').write_text('verified-acp')\""
)
RESUME = (
    'python -c "from pathlib import Path; '
    "Path('resumed.txt').write_text(Path('marker.txt').read_text())\""
)
LONG = (
    'python -c "from pathlib import Path; import os,time; '
    "Path('pid.txt').write_text(str(os.getpid())); time.sleep(60)\""
)


class OllamaModel(BaseHTTPRequestHandler):
    """Forward only the explicitly selected model to the local Ollama server."""

    model: str

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        requested = json.loads(body).get("model")
        models.add(requested if isinstance(requested, str) else "<missing>")
        if requested != self.model:
            self.send_error(400, "Unexpected model")
            return
        request = Request(  # nosec B310: Fixed loopback endpoint.
            "http://127.0.0.1:11434/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=180) as response:  # nosec B310
                self.send_response(200)
                self.send_header("Content-Type", response.headers["Content-Type"])
                self.end_headers()
                for line in response:
                    self.wfile.write(line)
                    self.wfile.flush()
        except OSError:
            self.close_connection = True


class WindowsJob:
    """Contain the Cline process and its future children before any prompt."""

    def __init__(self):
        self.kernel = kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel.TerminateJobObject.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def attach(self, process):
        if not self.kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self):
        if not self.kernel.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        try:
            self.terminate()
        finally:
            self.kernel.CloseHandle(self.handle)


@contextmanager
def connection(command, worktree, env, use_job):
    job = WindowsJob() if use_job else None
    client = None
    try:
        client = Client(
            command, worktree, env, allow=False, attach=job.attach if job else None
        )
        yield client, job
    finally:
        try:
            if job:
                job.close()
        finally:
            if client:
                if client.process.poll() is None:
                    client.process.kill()
                client.process.wait(timeout=10)


def select_model(client, session, model):
    reply = client.call(
        "session/set_config_option",
        {"sessionId": session, "configId": "model", "value": model},
    )
    values = {
        option["id"]: option.get("currentValue") for option in reply["configOptions"]
    }
    if values["provider"] != "openai-compatible" or values["model"] != model:
        raise ValueError("Cline did not select the requested provider and model.")


def prompt_command(client, session, command):
    client.allow = command
    return client.prompt(
        session,
        f"Run exactly this one command in the assigned worktree: RUN<<{command}>>. "
        "Use run_commands, then finish. Do not run any other commands.",
    )


class ProbeSession:
    """Adapt the real ACP turn to the shared Session event and stop contract."""

    def __init__(self, client, session, attempt, command, job):
        self.client, self.session, self.attempt = client, session, attempt
        self.job = job
        self.number = prompt_command(client, session, command)
        self.cleaned = Event()
        self.cleanup_ok = False
        self.result = None

    def events(self):
        yield RunnerEvent("started", self.attempt, self.session)
        cursor = 0
        deadline = time.monotonic() + 180
        while True:
            with self.client.ready:
                ready = self.client.ready.wait_for(
                    lambda cursor=cursor: (
                        self.number in self.client.replies
                        or len(self.client.updates) > cursor
                    ),
                    max(0, deadline - time.monotonic()),
                )
                if not ready:
                    raise TimeoutError("Cline did not complete the turn.")
                updates = self.client.updates[cursor:]
                cursor += len(updates)
                done = self.number in self.client.replies
            for update in updates:
                if update in ("tool_call", "tool_call_update", "agent_message_chunk"):
                    yield RunnerEvent("progress", self.attempt, self.session)
            if done:
                break
        self.result = self.client.wait(self.number)
        reason = self.result["stopReason"]
        kind = "failed"
        if reason == "end_turn":
            kind = "succeeded"
        elif reason == "cancelled" and self.cleaned.wait(30) and self.cleanup_ok:
            kind = "stopped"
        yield RunnerEvent(kind, self.attempt, self.session)

    def stop(self):
        try:
            self.client.send(
                {"method": "session/cancel", "params": {"sessionId": self.session}}
            )
            self.client.wait(self.number)
            if self.job:
                self.job.terminate()
                self.client.process.wait(timeout=10)
                self.cleanup_ok = True
            else:
                stop = Thread(
                    target=end_process, args=(self.client.process,), daemon=True
                )
                stop.start()
                stop.join(timeout=15)
                self.cleanup_ok = not stop.is_alive()
        finally:
            self.cleaned.set()

    def close(self):
        if self.client.process.poll() is None:
            if self.job:
                self.job.terminate()
            else:
                self.client.process.kill()
            self.client.process.wait(timeout=10)


def wait_for_child(worktree):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            return int((worktree / "pid.txt").read_text())
        except (OSError, ValueError):
            time.sleep(0.1)
    raise TimeoutError("The long-running command did not start.")


def verify(command, model, real, use_job):
    check = unittest.TestCase()
    if real and model not in (
        installed_models("ollama", "http://127.0.0.1:11434") or set()
    ):
        raise ValueError("Choose an installed, locally served Ollama model.")
    if use_job and sys.platform != "win32":
        raise ValueError("Windows Job Objects require Windows.")
    root = Path(tempfile.mkdtemp(prefix="cline-acp-lifecycle-"))
    home = root / "home"
    home.mkdir()
    config = root / "config"
    data = config / "data"
    data.mkdir(parents=True)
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
        source, root / "worktrees", uuid4(), git(source, "rev-parse", "HEAD")
    )
    with patch.dict(os.environ, dict.fromkeys(SENTINELS, "test-placeholder")):
        base = runner_environment()
    check.assertFalse(set(SENTINELS) & set(base))
    env = {
        **base,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CLINE_DIR": str(config),
        "CLINE_DATA_DIR": str(data),
        "CLINE_PROVIDER_SETTINGS_PATH": str(data / "settings" / "providers.json"),
        "CLINE_TRUST_WORKSPACE": "1",
        "NO_PROXY": "localhost,127.0.0.1",
    }
    OllamaModel.model = model
    handler = OllamaModel if real else ScriptedModel
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    report = {"files": str(root), "requested model": model}
    print(json.dumps(report), flush=True)
    try:
        subprocess.run(  # nosec B603: No shell, isolated configuration.
            [
                *command,
                "auth",
                "-p",
                "openai-compatible",
                "-k",
                "none",
                "-m",
                model,
                "-b",
                url,
            ],
            env=env,
            cwd=worktree,
            check=True,
            capture_output=True,
            timeout=40,
        )
        env.update(
            CLINE_API_KEY="none", CLINE_PROVIDER="openai-compatible", CLINE_MODEL=model
        )
        place = {"cwd": str(worktree), "mcpServers": []}
        with connection(command, worktree, env, use_job) as (client, job):
            opened = client.call("session/new", place)
            session = opened["sessionId"]
            report["initial model"] = opened["models"]["currentModelId"]
            select_model(client, session, model)
            turn = ProbeSession(client, session, "start", START, job)
            assert_lifecycle(check, list(turn.events()), "start")
            check.assertEqual((worktree / "marker.txt").read_text(), "verified-acp")
            report["start"] = turn.result["stopReason"]
            report["permission requests"] = client.permissions
            report["permission options"] = client.permission_options
            report["permission raw command"] = client.permission_calls[0]["rawInput"][
                "commands"
            ] == [START]
            report["start updates"] = sorted(set(client.updates))
            report["reported usage"] = [
                item
                for item in client.notifications
                if item.get("sessionUpdate") == "usage_update"
            ]
            report["session info"] = [
                item
                for item in client.notifications
                if item.get("sessionUpdate") == "session_info_update"
            ]
            print(json.dumps(report), flush=True)
        with connection(command, worktree, env, use_job) as (client, job):
            client.call("session/load", {"sessionId": session, **place})
            select_model(client, session, model)
            turn = ProbeSession(client, session, "resume", RESUME, job)
            assert_lifecycle(check, list(turn.events()), "resume")
            check.assertEqual((worktree / "resumed.txt").read_text(), "verified-acp")
            report["resumed in a new process"] = True
            print(json.dumps(report), flush=True)
        with connection(command, worktree, env, use_job) as (client, job):
            session = client.call("session/new", place)["sessionId"]
            select_model(client, session, model)
            turn = ProbeSession(client, session, "stop", LONG, job)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(lambda: list(turn.events()))
                try:
                    pid = wait_for_child(worktree)
                    check.assertTrue(process_alive(pid))
                    turn.stop()
                    events = future.result(timeout=40)
                finally:
                    turn.close()
            report["cancel reply"] = turn.result["stopReason"]
            report["terminal event"] = events[-1].kind
            report["cleanup method"] = (
                "Windows Job Object" if job else "shared end_process"
            )
            report["process cleanup returned"] = turn.cleanup_ok
        time.sleep(5)
        report["command outlives cancellation"] = process_alive(pid)
        if report["command outlives cancellation"]:
            with suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        report["models actually requested"] = sorted(models)
        report["credential sentinel absent in command"] = True
        print(json.dumps(report, indent=2), flush=True)
        check.assertEqual(report["cancel reply"], "cancelled")
        check.assertTrue(report["process cleanup returned"])
        check.assertFalse(report["command outlives cancellation"])
        check.assertEqual(report["terminal event"], "stopped")
        check.assertEqual(models, {model})
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-model", help="An installed local Ollama model")
    parser.add_argument(
        "--windows-job",
        action="store_true",
        help="Contain and stop Cline with a Windows Job Object",
    )
    parser.add_argument("command", nargs="+", help="Native Cline executable")
    options = parser.parse_args()
    verify(
        options.command,
        options.ollama_model or "scripted",
        bool(options.ollama_model),
        options.windows_job,
    )
