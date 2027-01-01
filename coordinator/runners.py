from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess  # nosec B404: The adapter launches the configured local executable.
import sys
import time
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event, Thread
from typing import Protocol
from uuid import UUID, uuid4

from coordinator.routing import PROVIDERS, UNSLOTH_KEY, installed_models, provider_url
from coordinator.slots import run_in_slot
from coordinator.store import Question, Store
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
class Limits:
    """When to stop an attempt. Zero dollars means no spend limit."""

    minutes: float = 60
    quiet_minutes: float = 15
    dollars: float = 0


@dataclass(frozen=True)
class Usage:
    """What a runner reported. None means it did not say."""

    dollars: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class RunnerInfo:
    name: str
    version: str
    available: bool
    resume: bool = False
    stop: bool = False
    detail: str = ""
    spend_limit: bool = False
    requires_route: bool = False


@dataclass(frozen=True)
class RunRequest:
    attempt: str
    worktree: Path
    brief: str
    limits: Limits = Limits()
    # The model a route chose, and whether it runs on this computer. Empty means the
    # runner's own default.
    model: str = ""
    local: bool = False
    # For a local model: "ollama" or "unsloth", and the server's http address.
    provider: str = ""
    address: str = ""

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
    usage: Usage | None = None
    question: Question | None = None


QUESTION_FILE = "arachne-question.json"


def take_question(worktree: Path) -> Question | None:
    """Read and remove the question an agent left in place of finished work."""
    path = worktree / QUESTION_FILE
    if not path.is_symlink() and not path.exists():
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65_536:
        raise ValueError("The agent asked a question that could not be read.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        texts = [data["question"], data["recommendation"]]
        lists = [data["options"], data.get("evidence", [])]
        details = {
            name: data.get(name, "")
            for name in (
                "comparison",
                "example",
                "verdict",
                "confidence",
                "method",
                "reconsider",
            )
        }
        costs = data.get("costs", [])
        diffs = data.get("diffs", [])
        valid = (
            all(
                isinstance(value, str) and len(value) <= 2000
                for value in details.values()
            )
            and isinstance(costs, list)
            and (not costs or len(costs) == len(lists[0]))
            and isinstance(diffs, list)
            and len(diffs) <= 24
            and all(
                isinstance(change, dict)
                and set(change) == {"option", "file", "diff"}
                and change["option"] in lists[0]
                and all(
                    isinstance(value, str) and value.strip()
                    for value in change.values()
                )
                for change in diffs
            )
            and all(isinstance(values, list) for values in lists)
            and 1 <= len(lists[0]) <= 4
            and len(lists[1]) <= 10
            and all(
                isinstance(text, str) and 0 < len(text.strip()) <= 2_000
                for text in [*texts, *lists[0], *lists[1], *costs]
            )
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("The agent asked a question that could not be read.")
    path.unlink()
    return Question(
        *texts, *map(tuple, lists), **details, costs=tuple(costs), diffs=tuple(diffs)
    )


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


def _signal_group(process: subprocess.Popen, name: str) -> None:
    with suppress(ProcessLookupError, PermissionError):
        if sys.platform == "win32":
            system = os.environ.get("SYSTEMROOT", r"C:\Windows")
            taskkill = os.path.join(system, "System32", "taskkill.exe")
            subprocess.run(  # nosec B603: Fixed tool and our own process ID.
                [taskkill, "/T", "/F", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
            )
        else:
            os.killpg(process.pid, getattr(signal, name))


def end_process(process: subprocess.Popen) -> None:
    """Stop a process that leads its own session, and everything it started."""
    if process.poll() is not None:
        return
    _signal_group(process, "SIGTERM")
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)
    _signal_group(process, "SIGKILL")
    process.wait()


class CliSession:
    """Read one CLI process as events. Subclasses translate its JSON lines."""

    def __init__(self, request: RunRequest, process: subprocess.Popen[str]):
        self.attempt = request.attempt
        self.worktree = request.worktree
        self.limits = request.limits
        self.process = process
        self.last_output = time.monotonic()
        self.reason = ""
        self.usage: Usage | None = None
        self.session: str | None = None
        self.completed = False
        self.failed = False
        self.stopped = False

    def _event(self, kind: str, message: str = "") -> RunnerEvent:
        ended = kind in ("succeeded", "failed", "stopped", "needs_input")
        usage = self.usage if ended else None
        return RunnerEvent(kind, self.attempt, self.session, message, usage=usage)

    def _finish(self) -> RunnerEvent:
        """Report a completed turn as finished work or as a question."""
        try:
            question = take_question(self.worktree)
        except (OSError, ValueError) as error:
            return self._event("failed", str(error))
        if question is None:
            return self._event("succeeded")
        return replace(self._event("needs_input"), question=question)

    def _watch(self, finished: Event) -> None:
        """Stop the process once it runs, or stays quiet, for too long."""
        limits, started = self.limits, time.monotonic()
        while not finished.wait(min(1, limits.minutes * 6, limits.quiet_minutes * 6)):
            now = time.monotonic()
            if now - started > limits.minutes * 60:
                self.reason = f"Stopped at the {limits.minutes:g} minute limit."
            elif now - self.last_output > limits.quiet_minutes * 60:
                self.reason = (
                    f"Stopped after {limits.quiet_minutes:g} minutes without output."
                )
            if self.reason:
                self.close()
                return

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
        finished = Event()
        self.last_output = time.monotonic()
        Thread(target=self._watch, args=(finished,), daemon=True).start()
        try:
            with stream as output:
                for line in output:
                    self.last_output = time.monotonic()
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(data, dict):
                        yield from self._translate(data)
            exit_code = process.wait()
            if self.stopped:
                yield self._event("stopped", self.reason)
            elif self.completed and not self.failed and self.session and not exit_code:
                yield self._finish()
            else:
                message = (
                    self.reason or "The runner exited without completing the turn."
                )
                yield self._event("failed", message)
        finally:
            finished.set()
            self._terminate()

    def _terminate(self) -> None:
        """Stop the runner and the commands it started."""
        end_process(self.process)

    def stop(self) -> None:
        raise ValueError("Stopping this live session has not been verified.")

    def close(self) -> None:
        """End the process because the coordinator is going away."""
        if self.process.poll() is None:
            self.stopped = True
            self._terminate()


def _launch(
    args: list[str],
    request: RunRequest,
    names: tuple[str, ...],
    *,
    overrides: dict[str, str] | None = None,
) -> subprocess.Popen[str]:
    directory = request.directory()
    with TemporaryFile() as prompt:
        prompt.write(request.brief.encode())
        prompt.seek(0)
        return subprocess.Popen(  # nosec B603: No shell; brief goes through stdin.
            args,
            cwd=directory,
            env={**runner_environment(*names), **(overrides or {})},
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


def _usage(data: dict) -> Usage:
    """Read reported usage. Anything missing or malformed stays unknown."""

    def number(value: object, kinds: tuple[type, ...]):
        known = isinstance(value, kinds) and not isinstance(value, bool)
        return value if known and value >= 0 else None

    tokens = data.get("usage")
    tokens = tokens if isinstance(tokens, dict) else {}
    read = number(tokens.get("input_tokens"), (int,))
    written = number(tokens.get("output_tokens"), (int,))
    # Claude Code counts cached input apart from the rest.
    for name in ("cache_creation_input_tokens", "cache_read_input_tokens"):
        if read is not None:
            read += number(tokens.get(name), (int,)) or 0
    if not read and not written:
        # A run stopped by its spend limit reports a cost but zero tokens.
        read = written = None
    return Usage(number(data.get("total_cost_usd"), (int, float)), read, written)


class CodexSession(CliSession):
    def __init__(
        self, request: RunRequest, process: subprocess.Popen[str], can_stop: bool
    ):
        super().__init__(request, process)
        self.can_stop = can_stop

    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        kind = data.get("type")
        if kind == "thread.started":
            yield from self._start_session(data.get("thread_id"))
        elif kind == "item.completed" and self.session:
            yield self._event("progress", "Codex completed a step.")
        elif kind == "turn.completed":
            self.completed = True
            self.usage = _usage(data)
        elif kind == "turn.failed":
            self.failed = True

    def stop(self) -> None:
        if not self.can_stop:
            raise ValueError("Stopping a live Codex session has not been verified.")
        self.close()


def codex_unsloth(address: str) -> list[str]:
    """Point Codex at an Unsloth server as a custom OpenAI-compatible provider.

    Routing checked the address is plain http on this computer, so it is safe
    inside the TOML string. Codex reads the key from UNSLOTH_API_KEY.
    """
    # Codex speaks only the Responses API; Unsloth serves it at /v1/responses.
    # shortcut: not yet run against a live Unsloth server with Codex.
    provider = (
        f'{{name="Unsloth", base_url="{address}/v1",'
        ' env_key="UNSLOTH_API_KEY", wire_api="responses"}'
    )
    return [
        "-c",
        'model_provider="unsloth"',
        "-c",
        f"model_providers.unsloth={provider}",
    ]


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
        verified = sys.platform == "win32" and version == "codex-cli 0.174.0"
        detail = "CLI detected. A live run requires configured Codex authentication."
        if not verified:
            detail += " Resume and stop are verified only for 0.174.0 on Windows."
        return RunnerInfo("Codex", version, True, verified, verified, detail)

    def start(self, request: RunRequest, resume: str | None = None) -> CodexSession:
        if not self.command:
            raise ValueError("Install the native Codex CLI or supply its executable.")
        info = self.describe()
        args = [
            *self.command,
            "-a",
            "never",
            "exec",
            "--json",
            "--sandbox",
            "workspace-write",
        ]
        overrides = {}
        if request.local and request.provider == "unsloth":
            args += codex_unsloth(request.address)
            # The key reaches only this process, under the name the provider names.
            key = os.environ.get("AGENT_SDLC_UNSLOTH_API_KEY", "")
            if key:
                overrides["UNSLOTH_API_KEY"] = key
        elif request.local:
            args += ["--oss", "--local-provider", "ollama"]
            # The same loopback address routing asked, so Codex finds the model.
            address = request.address or provider_url("ollama")
            overrides["CODEX_OSS_BASE_URL"] = f"{address}/v1"
        if request.model:
            args += ["--model", request.model]
        if resume is not None:
            if not info.resume:
                raise ValueError("Resuming a live Codex session has not been verified.")
            args += ["resume", "-c", 'approval_policy="never"', str(UUID(resume))]
        args.append("-")
        return CodexSession(
            request,
            _launch(args, request, self.environment, overrides=overrides),
            info.stop,
        )


class ClaudeCodeSession(CliSession):
    def __init__(
        self, request: RunRequest, process: subprocess.Popen[str], can_stop: bool
    ):
        super().__init__(request, process)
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
            self.usage = _usage(data)
            if data.get("subtype") == "error_max_budget_usd":
                self.stopped = True
                self.reason = f"Stopped at the ${self.limits.dollars:g} spend limit."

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
        return RunnerInfo(
            "Claude Code", version, True, verified, verified, detail, spend_limit=True
        )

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
        if request.limits.dollars:
            args += ["--max-budget-usd", f"{request.limits.dollars:g}"]
        if request.local:
            raise ValueError("Claude Code with a local model has not been verified.")
        if request.model:
            args += ["--model", request.model]
        if resume is not None:
            if not info.resume:
                raise ValueError(
                    "Resuming is not verified for this Claude Code install."
                )
            args += ["--resume", str(UUID(resume))]
        return ClaudeCodeSession(
            request, _launch(args, request, self.environment), info.stop
        )


CLINE_SESSION_ID = re.compile(r"conv_[0-9]+_[a-z0-9]+")


class ClineSession(CliSession):
    def __init__(
        self, request: RunRequest, process: subprocess.Popen[str], can_stop: bool
    ):
        super().__init__(request, process)
        self.can_stop = can_stop

    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        kind = data.get("type")
        if kind == "hook_event":
            yield from self._started(data, "taskId")
        elif kind == "agent_event":
            event = data.get("event")
            if isinstance(event, dict):
                yield from self._started(event, "conversationId")
                if self.session and event.get("type") == "iteration_end":
                    yield self._event("progress", "Cline completed a step.")
        elif kind == "run_result":
            reason = data.get("finishReason")
            self.completed = reason == "completed"
            # Cline also says "aborted" when it gives up after repeated errors.
            # Only our own stop counts as stopped, and close() records that.
            self.failed = not self.completed
            usage = data.get("usage")
            if isinstance(usage, dict):
                self.usage = _usage(
                    {
                        "total_cost_usd": usage.get("totalCost"),
                        "usage": {
                            "input_tokens": usage.get("inputTokens"),
                            "output_tokens": usage.get("outputTokens"),
                        },
                    }
                )

    def _started(self, data: dict, field: str) -> Iterator[RunnerEvent]:
        native = data.get(field)
        if (
            not data.get("parentAgentId")
            and self.session is None
            and isinstance(native, str)
            and CLINE_SESSION_ID.fullmatch(native)
        ):
            self.session = native
            yield self._event("started")

    def stop(self) -> None:
        if not self.can_stop:
            raise ValueError("Stopping is not verified for this Cline install.")
        self.close()


class ClineRunner:
    environment = ("CLINE_TRUST_WORKSPACE",)

    def __init__(self, command: tuple[str, ...] | None = None):
        self.command = command if command is not None else self._discover()

    @staticmethod
    def _discover() -> tuple[str, ...]:
        executable = shutil.which("cline.exe" if sys.platform == "win32" else "cline")
        if executable:
            return (executable,)
        if sys.platform == "win32":
            shim, node = shutil.which("cline.cmd"), shutil.which("node.exe")
            if shim and node:
                entry = Path(shim).parent / "node_modules" / "cline" / "bin" / "cline"
                if entry.is_file():
                    return (node, str(entry))
        return ()

    def describe(self) -> RunnerInfo:
        version = _version(self.command, self.environment) if self.command else None
        if not version:
            return RunnerInfo(
                "Cline", "", False, detail="Install and authenticate the Cline CLI."
            )
        verified = sys.platform == "win32" and version == "3.0.77"
        detail = "CLI detected. A live run requires configured Cline authentication and workspace trust."
        detail += " It runs every tool without asking. Headless resume is unavailable."
        if not verified:
            detail += " Stop is verified only for 3.0.77 on Windows."
        return RunnerInfo("Cline", version, True, stop=verified, detail=detail)

    def start(self, request: RunRequest, resume: str | None = None) -> ClineSession:
        if resume is not None:
            raise ValueError("Resuming a headless Cline session is not supported.")
        info = self.describe()
        if not info.available:
            raise ValueError(info.detail)
        args = [*self.command, "--json", "--verbose"]
        args += ["Follow the task brief on standard input."]
        return ClineSession(
            request, _launch(args, request, self.environment), info.stop
        )


class OpenCodeSession(CliSession):
    def __init__(
        self,
        request: RunRequest,
        process: subprocess.Popen[str],
        config: TemporaryDirectory,
    ):
        super().__init__(request, process)
        self.config = config

    def _translate(self, data: dict) -> Iterator[RunnerEvent]:
        kind = data.get("type")
        session = data.get("sessionID")
        if (
            self.session is None
            and isinstance(session, str)
            and re.fullmatch(r"ses_[A-Za-z0-9]{1,100}", session)
        ):
            self.session = session
            yield self._event("started")
        if kind == "error" and session in (None, self.session):
            self.failed = True
        if not self.session or session != self.session:
            return
        if kind == "step_start":
            self.completed = False
        elif kind in ("text", "tool_use", "reasoning"):
            yield self._event("progress", "OpenCode completed a step.")
        elif kind == "step_finish":
            part = data.get("part")
            if not isinstance(part, dict):
                return
            self.completed = part.get("reason") == "stop"
            tokens = part.get("tokens")
            tokens = tokens if isinstance(tokens, dict) else {}
            cache = tokens.get("cache")
            cache = cache if isinstance(cache, dict) else {}
            step = _usage(
                {
                    "usage": {
                        "input_tokens": tokens.get("input"),
                        "output_tokens": tokens.get("output"),
                        "cache_read_input_tokens": cache.get("read"),
                        "cache_creation_input_tokens": cache.get("write"),
                    },
                    "total_cost_usd": part.get("cost"),
                }
            )
            if self.usage is None:
                self.usage = step
            else:

                def total(old, new):
                    return old + new if old is not None and new is not None else None

                self.usage = Usage(
                    total(self.usage.dollars, step.dollars),
                    total(self.usage.input_tokens, step.input_tokens),
                    total(self.usage.output_tokens, step.output_tokens),
                )

    def _terminate(self) -> None:
        try:
            super()._terminate()
        finally:
            self.config.cleanup()


class OpenCodeRunner:
    environment: tuple[str, ...] = ()

    def __init__(self, command: tuple[str, ...] | None = None):
        self.command = command if command is not None else self._discover()

    @staticmethod
    def _discover() -> tuple[str, ...]:
        if sys.platform == "win32":
            shim = shutil.which("opencode.cmd")
            if shim:
                root = (
                    Path(shim).parent / "node_modules" / "opencode-ai" / "node_modules"
                )
                for package in (
                    "opencode-windows-x64",
                    "opencode-windows-arm64",
                    "opencode-windows-x64-baseline",
                ):
                    native = root / package / "bin" / "opencode.exe"
                    if native.is_file():
                        return (str(native),)
        executable = shutil.which(
            "opencode.exe" if sys.platform == "win32" else "opencode"
        )
        return (executable,) if executable else ()

    def describe(self) -> RunnerInfo:
        version = _version(self.command, self.environment) if self.command else None
        if not version:
            return RunnerInfo(
                "OpenCode", "", False, detail="Install the native OpenCode CLI."
            )
        if not version.startswith("1."):
            return RunnerInfo(
                "OpenCode",
                version,
                False,
                detail="Use OpenCode 1.x; its JSON CLI and local provider config are supported.",
            )
        return RunnerInfo(
            "OpenCode",
            version,
            True,
            detail="Choose an Ollama or Unsloth model in Settings → Routes. Resume and stop are not verified.",
            requires_route=True,
        )

    def start(self, request: RunRequest, resume: str | None = None) -> OpenCodeSession:
        if resume is not None:
            raise ValueError("OpenCode resume has not been verified.")
        provider = request.provider or "ollama"
        if not request.local or provider not in PROVIDERS or not request.model:
            raise ValueError(
                "Choose Routes and configure an Ollama or Unsloth model for OpenCode."
            )
        address = provider_url(provider, request.address)
        name = PROVIDERS[provider][2]
        if request.model not in (installed_models(provider, address) or set()):
            raise ValueError(f"OpenCode requires an installed local {name} model.")
        info = self.describe()
        if not info.available:
            raise ValueError(info.detail)
        model = request.model
        context = int(os.environ.get("AGENT_SDLC_OPENCODE_CONTEXT", "32768"))
        output = int(os.environ.get("AGENT_SDLC_OPENCODE_OUTPUT", "16384"))
        if not 0 < output < context:
            raise ValueError(
                "OpenCode output tokens must be positive and smaller than its context window."
            )
        options = {"baseURL": f"{address}/v1"}
        key = os.environ.get(UNSLOTH_KEY, "") if provider == "unsloth" else ""
        if provider == "unsloth":
            options["apiKey"] = "{env:UNSLOTH_API_KEY}"
        settings = {
            "enabled_providers": [provider],
            "model": f"{provider}/{model}",
            "provider": {
                provider: {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": name,
                    "options": options,
                    "models": {
                        model: {
                            "name": model,
                            "limit": {"context": context, "output": output},
                            "tool_call": True,
                        }
                    },
                }
            },
            "permission": {"webfetch": "deny", "websearch": "deny"},
        }
        config = TemporaryDirectory(
            prefix="arachne-opencode-", ignore_cleanup_errors=True
        )
        overrides = {
            "XDG_CONFIG_HOME": config.name,
            "OPENCODE_CONFIG_CONTENT": json.dumps(settings),
            "OPENCODE_DISABLE_PROJECT_CONFIG": "true",
            "OPENCODE_DISABLE_MODELS_FETCH": "true",
            "OPENCODE_DISABLE_AUTOUPDATE": "true",
        }
        if key:
            overrides["UNSLOTH_API_KEY"] = key
        args = [
            *self.command,
            "run",
            "--pure",
            "--format",
            "json",
            "--model",
            f"{provider}/{model}",
        ]
        try:
            process = _launch(args, request, self.environment, overrides=overrides)
        except BaseException:
            config.cleanup()
            raise
        return OpenCodeSession(request, process, config)


def local_runners() -> dict[str, Runner]:
    return {
        "scripted": ScriptedRunner(),
        "claude": ClaudeCodeRunner(),
        "codex": CodexRunner(),
        "cline": ClineRunner(),
        "opencode": OpenCodeRunner(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Observe a coding runner in a worktree."
    )
    parser.add_argument(
        "runner", choices=("scripted", "codex", "claude", "cline", "opencode")
    )
    parser.add_argument("--model", help="Local model for OpenCode.")
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,
        default="ollama",
        help="Local provider for OpenCode.",
    )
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
    elif options.runner == "cline":
        runner = ClineRunner()
    elif options.runner == "opencode":
        runner = OpenCodeRunner()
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
        request = RunRequest(
            str(attempt),
            worktree,
            brief,
            model=options.model or "",
            local=options.runner == "opencode",
            provider=options.provider if options.runner == "opencode" else "",
        )
        for event in run_in_slot(Store(options.db), runner, request, options.role):
            print(json.dumps(asdict(event)), flush=True)
            if event.kind in ("failed", "stopped", "needs_input"):
                return 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
