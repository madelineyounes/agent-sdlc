from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess  # nosec B404: The adapter launches the configured local executable.
import sys
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import Protocol
from uuid import UUID, uuid4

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


class CodexSession:
    def __init__(self, attempt: str, process: subprocess.Popen[str]):
        self.attempt = attempt
        self.process = process
        self.session: str | None = None

    def _event(self, kind: str, message: str = "") -> RunnerEvent:
        return RunnerEvent(kind, self.attempt, self.session, message)

    def events(self) -> Iterator[RunnerEvent]:
        process = self.process
        stream = process.stdout
        if stream is None:
            raise RuntimeError("Codex output was not connected.")
        completed = False
        failed = False
        try:
            with stream as output:
                for line in output:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    kind = data.get("type")
                    if kind == "thread.started" and self.session is None:
                        try:
                            self.session = str(UUID(data["thread_id"]))
                        except (AttributeError, KeyError, TypeError, ValueError):
                            continue
                        yield self._event("started")
                    elif kind == "item.completed" and self.session:
                        yield self._event("progress", "Codex completed a step.")
                    elif kind == "turn.completed":
                        completed = True
                    elif kind == "turn.failed":
                        failed = True
            exit_code = process.wait()
            if completed and not failed and self.session and exit_code == 0:
                yield self._event("succeeded")
            else:
                yield self._event("failed", "Codex exited without completing the turn.")
        finally:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        process.kill()
                    process.wait()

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
        try:
            result = subprocess.run(  # nosec B603: An argv-only version probe.
                [*self.command, "--version"],
                env=runner_environment(*self.environment),
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return RunnerInfo(
                "Codex", "", False, detail="Could not query the Codex CLI."
            )
        return RunnerInfo(
            "Codex",
            result.stdout.strip()[:100],
            True,
            detail="CLI detected. A live run requires configured Codex authentication.",
        )

    def start(self, request: RunRequest, resume: str | None = None) -> CodexSession:
        if resume is not None:
            raise ValueError("Resuming a live Codex session has not been verified.")
        if not self.command:
            raise ValueError("Install the native Codex CLI or supply its executable.")
        directory = request.directory()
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
        with TemporaryFile() as prompt:
            prompt.write(request.brief.encode())
            prompt.seek(0)
            process = subprocess.Popen(  # nosec B603: No shell; brief goes through stdin.
                args,
                cwd=directory,
                env=runner_environment(*self.environment),
                stdin=prompt,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        return CodexSession(request.attempt, process)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Observe a coding runner in a worktree."
    )
    parser.add_argument("runner", choices=("scripted", "codex"))
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--codex-executable", type=Path)
    parser.add_argument("--starting-commit", help="Full commit ID for a new worktree.")
    parser.add_argument(
        "--worktree-root", type=Path, help="Root for allocated worktrees."
    )
    options = parser.parse_args()
    if (options.starting_commit is None) != (options.worktree_root is None):
        parser.error("Supply --starting-commit and --worktree-root together.")
    runner: Runner
    if options.runner == "scripted":
        runner = ScriptedRunner()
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
        session = runner.start(RunRequest(str(attempt), worktree, brief))
        for event in session.events():
            print(json.dumps(asdict(event)), flush=True)
            if event.kind in ("failed", "stopped"):
                return 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
