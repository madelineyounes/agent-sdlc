"""Check Cline over ACP against a scripted local model. See README.md."""

from __future__ import annotations

import json
import os
import signal
import subprocess  # nosec B404: Runs the Cline executable the caller names.
import sys
import tempfile
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from coordinator.runners import end_process, runner_environment

LONG = "RUN<<echo $$ > pid.txt; sleep 60>>"
models: set[str] = set()


class ScriptedModel(BaseHTTPRequestHandler):
    """Ask for the command between RUN<< and >> once, then finish."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        models.add(body["model"])
        messages = body["messages"]
        turns = []
        for index, message in enumerate(messages):
            if message["role"] == "user":
                _, start, rest = json.dumps(message["content"]).partition("RUN<<")
                command, end, _ = rest.partition(">>")
                if start and end:
                    turns.append((index, command))
        index, found = turns[-1]
        command = json.loads(f'"{found}"')
        ran = any(message["role"] == "tool" for message in messages[index:])
        tools = {tool["function"]["name"] for tool in body.get("tools", [])}
        if not ran:
            self.reply(tool=("run_commands", {"commands": [command]}))
        elif "submit_and_exit" in tools:
            done = {"summary": "The scripted command ran.", "verified": True}
            self.reply(tool=("submit_and_exit", done))
        else:
            self.reply(text="Done.")

    def reply(self, text: str = "", tool: tuple[str, dict] | None = None):
        delta: dict = {"role": "assistant", "content": text}
        if tool:
            call = {"name": tool[0], "arguments": json.dumps(tool[1])}
            name = f"call_{time.monotonic_ns()}"
            delta["tool_calls"] = [
                {"index": 0, "id": name, "type": "function", "function": call}
            ]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for part, reason in ((delta, None), ({}, "tool_calls" if tool else "stop")):
            choice = {"index": 0, "delta": part, "finish_reason": reason}
            chunk = {
                "id": "scripted",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "scripted",
                "choices": [choice],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "total_tokens": 110,
                },
            }
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


class Client:
    """The few ACP v1 messages this check needs."""

    def __init__(
        self, command, worktree: Path, env: dict, allow: bool | str = True, attach=None
    ):
        self.process = subprocess.Popen(  # nosec B603: No shell.
            [*command, "--acp"],
            cwd=worktree,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        if attach is not None:
            try:
                attach(self.process)
            except OSError:
                self.process.kill()
                self.process.wait(timeout=10)
                raise
        self.allow, self.count = allow, 0
        self.replies: dict[int, dict] = {}
        self.updates: list[str] = []
        self.notifications: list[dict] = []
        self.permissions: list[str] = []
        self.permission_calls: list[dict] = []
        self.permission_options: list[list[str]] = []
        self.ready = Condition()
        Thread(target=self._read, daemon=True).start()
        params = {"protocolVersion": 1, "clientCapabilities": {}}
        self.capabilities = self.call("initialize", params)["agentCapabilities"]

    def send(self, message: dict):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def _read(self):
        for line in self.process.stdout:
            data = json.loads(line)
            with self.ready:
                if data.get("method") == "session/request_permission":
                    tool_call = data["params"]["toolCall"]
                    self.permission_calls.append(tool_call)
                    self.permission_options.append(
                        [option["optionId"] for option in data["params"]["options"]]
                    )
                    title = tool_call["title"]
                    self.permissions.append(title)
                    commands = tool_call.get("rawInput", {}).get("commands")
                    allowed = self.allow is True or (
                        isinstance(self.allow, str)
                        and tool_call.get("kind") == "execute"
                        and commands == [self.allow]
                    )
                    choice = "allow_once" if allowed else "reject_once"
                    outcome = {"outcome": "selected", "optionId": choice}
                    self.send({"id": data["id"], "result": {"outcome": outcome}})
                elif data.get("method") == "session/update":
                    update = data["params"]["update"]
                    self.updates.append(update["sessionUpdate"])
                    self.notifications.append(update)
                elif "method" not in data:
                    self.replies[data["id"]] = data
                self.ready.notify_all()

    def begin(self, method: str, params: dict) -> int:
        self.count += 1
        self.send({"id": self.count, "method": method, "params": params})
        return self.count

    def wait(self, number: int, timeout: float = 30) -> dict:
        with self.ready:
            if not self.ready.wait_for(lambda: number in self.replies, timeout):
                raise TimeoutError("Cline did not answer.")
        reply = self.replies[number]
        if "error" in reply:
            raise ValueError(reply["error"]["message"])
        return reply["result"]

    def call(self, method: str, params: dict) -> dict:
        return self.wait(self.begin(method, params))

    def prompt(self, session: str, text: str) -> int:
        blocks = [{"type": "text", "text": text}]
        return self.begin("session/prompt", {"sessionId": session, "prompt": blocks})


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


def child(worktree: Path) -> int:
    for _ in range(200):
        with suppress(OSError, ValueError):
            return int((worktree / "pid.txt").read_text())
        time.sleep(0.1)
    raise TimeoutError("The command did not start.")


def outlives(pid: int) -> bool:
    time.sleep(5)
    if not alive(pid):
        return False
    os.killpg(os.getpgid(pid), signal.SIGKILL)
    return True


def main() -> int:
    if sys.platform != "linux" or len(sys.argv) < 2:
        print("Usage (Linux only): check.py <cline command>", file=sys.stderr)
        return 2
    command = sys.argv[1:]
    server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
    Thread(target=server.serve_forever, daemon=True).start()
    root = Path(tempfile.mkdtemp(prefix="cline-acp-"))
    base = {
        **runner_environment(),
        "HOME": str(root / "home"),
        "NO_PROXY": "127.0.0.1",
        "CLINE_TRUST_WORKSPACE": "1",
    }
    (root / "home").mkdir()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    saved = ["-p", "openai-compatible", "-k", "none", "-m", "scripted", "-b", url]
    subprocess.run(  # nosec B603: No shell.
        [*command, "auth", *saved], env=base, check=True, capture_output=True
    )

    def worktree(name: str) -> Path:
        path = root / name
        subprocess.run(["git", "init", "-q", str(path)], check=True)  # nosec B603 B607
        return path

    def place(path: Path) -> dict:
        return {"cwd": str(path), "mcpServers": []}

    report: dict[str, object] = {"files": str(root)}
    path = worktree("saved-provider")
    client = Client(command, path, base)
    report["advertises"] = client.capabilities
    try:
        client.call("session/new", place(path))
        report["saved provider accepted"] = True
    except ValueError as error:
        report["saved provider accepted"] = str(error)
    end_process(client.process)

    env = {
        **base,
        "CLINE_API_KEY": "none",
        "CLINE_PROVIDER": "openai-compatible",
        "CLINE_MODEL": "scripted",
    }
    path = worktree("resume")
    client = Client(command, path, env)
    session = client.call("session/new", place(path))["sessionId"]
    reply = client.wait(client.prompt(session, "RUN<<echo hi > marker.txt>>"))
    report["start"] = reply["stopReason"], (path / "marker.txt").exists()
    report["permission requests"] = client.permissions
    report["updates"] = sorted(set(client.updates))
    report["models requested"] = sorted(models)
    end_process(client.process)
    client = Client(command, path, env)
    client.call("session/load", {"sessionId": session, **place(path)})
    client.wait(client.prompt(session, "RUN<<cp marker.txt resumed.txt>>"))
    report["resume in a new process"] = (path / "resumed.txt").exists()
    end_process(client.process)

    path = worktree("reject")
    client = Client(command, path, env, allow=False)
    session = client.call("session/new", place(path))["sessionId"]
    client.wait(client.prompt(session, "RUN<<echo hi > marker.txt>>"))
    report["rejected command ran"] = (path / "marker.txt").exists()
    end_process(client.process)

    for name in ("cancel", "kill only"):
        path = worktree(name.replace(" ", "-"))
        client = Client(command, path, env)
        session = client.call("session/new", place(path))["sessionId"]
        number = client.prompt(session, LONG)
        pid = child(path)
        if name == "cancel":
            params = {"sessionId": session}
            client.send({"method": "session/cancel", "params": params})
            report["cancel reply"] = client.wait(number)["stopReason"]
        end_process(client.process)
        report[f"command outlives {name}"] = outlives(pid)

    for name, extra in (("default", []), ("no auto-approve", ["false"])):
        path = worktree(name.replace(" ", "-"))
        flags = ["--auto-approve", *extra] if extra else []
        done = subprocess.run(  # nosec B603: No shell.
            [*command, "--json", *flags, "Follow the task brief on standard input."],
            input="RUN<<echo hi > marker.txt>>",
            cwd=path,
            env=base,
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
        results = [json.loads(x) for x in done.stdout.splitlines() if "run_result" in x]
        reason = results[-1]["finishReason"] if results else None
        report[f"headless {name}"] = reason, (path / "marker.txt").exists()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
