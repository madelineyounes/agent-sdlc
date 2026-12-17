from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess  # nosec B404: The adapter launches the configured local executable.
import sys
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import Protocol
from uuid import UUID, uuid4

from coordinator.slots import run_in_slot
from coordinator.store import Store
from coordinator.worktrees import allocate_worktree

# What any command-line tool needs to find its files, network, and locale.
BASE_ENVIRONMENT = frozenset(
    (
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "TERM",
        "TZ",
        "LANG",
        "LANGUAGE",
        "TMPDIR",
        "TMP",
        "TEMP",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "XDG_RUNTIME_DIR",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "OS",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "USERNAME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "ALLUSERSPROFILE",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
    )
)


def runner_environment(*names: str) -> dict[str, str]:
    """Copy only basic variables and the ones an adapter names for its CLI."""
    allowed = BASE_ENVIRONMENT.union(names)
    return {
        name: value
        for name, value in os.environ.items()
        if name.upper() in allowed or name.startswith("LC_")
    }


@dataclass(frozen=True)
class RunnerInfo:
    name: str
    version: str
    available: bool
    resume: bool = False
    stop: bool = False
    detail: str = ""


@dataclass(frozen=True)
class RunRequest:
    attempt: str
    worktree: Path
    brief: str

    def directory(self) -> Path:
        directory = self.worktree.resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Select an existing worktree directory.")
        return directory


@dataclass(frozen=True)
class RunnerEvent:
    kind: str
    attempt: str
    native_session: str | None
    message: str = ""
    version: int = 1


class Session(Protocol):
    def events(self) -> Iterator[RunnerEvent]: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


class Runner(Protocol):
    def describe(self) -> RunnerInfo: ...
    def start(self, request: RunRequest, resume: str | None = None) -> Session: ...


class ScriptedSession:
    def __init__(self, attempt: str, session: str):
        self.attempt = attempt
        self.session = session
        self.stopped = False

    def events(self) -> Iterator[RunnerEvent]:
        yield RunnerEvent("started", self.attempt, self.session)
        if not self.stopped:
            yield RunnerEvent("progress", self.attempt, self.session, "Scripted step")
        kind = "stopped" if self.stopped else "succeeded"
        yield RunnerEvent(kind, self.attempt, self.session)

    def stop(self) -> None:
        self.stopped = True

    close = stop


class ScriptedRunner:
    def __init__(self):
        self.sessions: dict[str, Path] = {}

    def describe(self) -> RunnerInfo:
        return RunnerInfo("Scripted", "1", available=True, resume=True, stop=True)

    def start(self, request: RunRequest, resume: str | None = None) -> ScriptedSession:
        directory = request.directory()
        if resume is not None and self.sessions.get(resume) != directory:
            raise ValueError("This scripted session belongs to another worktree.")
        session = resume or str(uuid4())
        self.sessions[session] = directory
        return ScriptedSession(request.attempt, session)


class CliSession:
    """Read one CLI process as events. Subclasses translate its JSON lines."""

    def __init__(self, attempt: str, process: subprocess.Popen[str]):
        self.attempt = attempt
        self.process = process
        self.session: str | None = None
        self.completed = False
        self.failed = False
        self.stopped = False

    def _event(self, kind: str, message: str = "") -> RunnerEvent:
        return RunnerEvent(kind, self.attempt, self.session, message)

    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        raise NotImplementedError

    def _start_session(self, value: object) -> Iterator[RunnerEvent]:
        if self.session is not None:
            return
        try:
            self.session = str(UUID(value))
        except (AttributeError, TypeError, ValueError):
            return
        yield self._event("started")

    def events(self) -> Iterator[RunnerEvent]:
        process = self.process
        stream = process.stdout
        if stream is None:
            raise RuntimeError("Runner output was not connected.")
        try:
            with stream as output:
                for line in output:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(data, dict):
                        yield from self._translate(data)
            exit_code = process.wait()
            if self.stopped:
                yield self._event("stopped")
            elif self.completed and not self.failed and self.session and not exit_code:
                yield self._event("succeeded")
            else:
                message = "The runner exited without completing the turn."
                yield self._event("failed", message)
        finally:
            self._terminate()

    def _signal(self, name: str) -> None:
        with suppress(ProcessLookupError, PermissionError):
            if sys.platform == "win32":
                self.process.terminate()
            else:
                os.killpg(self.process.pid, getattr(signal, name))

    def _terminate(self) -> None:
        """Stop the runner and, outside Windows, the commands it started."""
        if self.process.poll() is not None:
            return
        self._signal("SIGTERM")
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        self._signal("SIGKILL")
        self.process.wait()

    def stop(self) -> None:
        raise ValueError("Stopping this live session has not been verified.")

    def close(self) -> None:
        """End the process because the coordinator is going away."""
        if self.process.poll() is None:
            self.stopped = True
            self._terminate()


def _launch(
    args: list[str], request: RunRequest, names: tuple[str, ...]
) -> subprocess.Popen[str]:
    directory = request.directory()
    with TemporaryFile() as prompt:
        prompt.write(request.brief.encode())
        prompt.seek(0)
        return subprocess.Popen(  # nosec B603: No shell; brief goes through stdin.
            args,
            cwd=directory,
            env=runner_environment(*names),
            stdin=prompt,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )


def _version(command: tuple[str, ...], names: tuple[str, ...]) -> str | None:
    try:
        result = subprocess.run(  # nosec B603: An argv-only version probe.
            [*command, "--version"],
            env=runner_environment(*names),
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()[:100]


class CodexSession(CliSession):
    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        kind = data.get("type")
        if kind == "thread.started":
            yield from self._start_session(data.get("thread_id"))
        elif kind == "item.completed" and self.session:
            yield self._event("progress", "Codex completed a step.")
        elif kind == "turn.completed":
            self.completed = True
        elif kind == "turn.failed":
            self.failed = True

    def stop(self) -> None:
        raise ValueError("Stopping a live Codex session has not been verified.")


class CodexRunner:
    environment = ("CODEX_HOME", "CODEX_API_KEY")

    def __init__(self, command: tuple[str, ...] | None = None):
        executable = shutil.which("codex.exe" if sys.platform == "win32" else "codex")
        self.command = (
            command if command is not None else ((executable,) if executable else ())
        )

    def describe(self) -> RunnerInfo:
        if not self.command:
            return RunnerInfo(
                "Codex", "", False, detail="Install the native Codex CLI."
            )
        version = _version(self.command, self.environment)
        if version is None:
            return RunnerInfo(
                "Codex", "", False, detail="Could not query the Codex CLI."
            )
        return RunnerInfo(
            "Codex",
            version,
            True,
            detail="CLI detected. A live run requires configured Codex authentication.",
        )

    def start(self, request: RunRequest, resume: str | None = None) -> CodexSession:
        if resume is not None:
            raise ValueError("Resuming a live Codex session has not been verified.")
        if not self.command:
            raise ValueError("Install the native Codex CLI or supply its executable.")
        args = [
            *self.command,
            "-a",
            "never",
            "exec",
            "--json",
            "--sandbox",
            "workspace-write",
            "-",
        ]
        return CodexSession(request.attempt, _launch(args, request, self.environment))


class ClaudeCodeSession(CliSession):
    def __init__(self, attempt: str, process: subprocess.Popen[str], can_stop: bool):
        super().__init__(attempt, process)
        self.can_stop = can_stop

    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        kind = data.get("type")
        if kind == "system" and data.get("subtype") == "init":
            yield from self._start_session(data.get("session_id"))
        elif kind == "assistant" and self.session:
            yield self._event("progress", "Claude Code completed a step.")
        elif kind == "result":
            succeeded = data.get("subtype") == "success" and not data.get("is_error")
            self.completed = succeeded
            self.failed = not succeeded

    def stop(self) -> None:
        if not self.can_stop:
            raise ValueError("Stopping is not verified for this Claude Code install.")
        if self.process.poll() is None:
            self.stopped = True
            self._terminate()


class ClaudeCodeRunner:
    environment = (
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_MODEL",
    )

    def __init__(self, command: tuple[str, ...] | None = None):
        executable = shutil.which("claude.exe" if sys.platform == "win32" else "claude")
        self.command = (
            command if command is not None else ((executable,) if executable else ())
        )

    def describe(self) -> RunnerInfo:
        if not self.command:
            return RunnerInfo(
                "Claude Code", "", False, detail="Install the Claude Code CLI."
            )
        version = _version(self.command, self.environment)
        if version is None:
            return RunnerInfo(
                "Claude Code", "", False, detail="Could not query the Claude Code CLI."
            )
        # Resume and stop were exercised against a live 2.1 CLI on macOS only.
        verified = sys.platform == "darwin" and version.startswith("2.1.")
        detail = "CLI detected. A live run requires Claude Code authentication."
        if not verified:
            detail += " Resume and stop are verified only for 2.1 on macOS."
        return RunnerInfo("Claude Code", version, True, verified, verified, detail)

    def start(
        self, request: RunRequest, resume: str | None = None
    ) -> ClaudeCodeSession:
        info = self.describe()
        if not info.available:
            raise ValueError(info.detail)
        args = [
            *self.command,
            "--print",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "acceptEdits",
        ]
        if resume is not None:
            if not info.resume:
                raise ValueError(
                    "Resuming is not verified for this Claude Code install."
                )
            args += ["--resume", str(UUID(resume))]
        return ClaudeCodeSession(
            request.attempt, _launch(args, request, self.environment), info.stop
        )


def local_runners() -> dict[str, Runner]:
    return {
        "scripted": ScriptedRunner(),
        "claude": ClaudeCodeRunner(),
        "codex": CodexRunner(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Observe a coding runner in a worktree."
    )
    parser.add_argument("runner", choices=("scripted", "codex", "claude"))
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--codex-executable", type=Path)
    parser.add_argument("--starting-commit", help="Full commit ID for a new worktree.")
    parser.add_argument(
        "--worktree-root", type=Path, help="Root for allocated worktrees."
    )
    parser.add_argument(
        "--role", choices=("lead", "worker", "delegated"), default="worker"
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("agent-sdlc.sqlite3"),
        help="Coordinator database that holds the shared execution slots.",
    )
    options = parser.parse_args()
    if (options.starting_commit is None) != (options.worktree_root is None):
        parser.error("Supply --starting-commit and --worktree-root together.")
    runner: Runner
    if options.runner == "scripted":
        runner = ScriptedRunner()
    elif options.runner == "claude":
        runner = ClaudeCodeRunner()
    else:
        executable = options.codex_executable
        if (
            executable
            and sys.platform == "win32"
            and executable.suffix.lower() != ".exe"
        ):
            parser.error("Use the native codex.exe on Windows.")
        command = (str(executable.resolve()),) if executable else None
        runner = CodexRunner(command)
    brief = sys.stdin.read()
    try:
        attempt = uuid4()
        worktree = options.worktree
        if options.starting_commit is not None:
            worktree = allocate_worktree(
                worktree, options.worktree_root, attempt, options.starting_commit
            )
        request = RunRequest(str(attempt), worktree, brief)
        for event in run_in_slot(Store(options.db), runner, request, options.role):
            print(json.dumps(asdict(event)), flush=True)
            if event.kind in ("failed", "stopped"):
                return 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
