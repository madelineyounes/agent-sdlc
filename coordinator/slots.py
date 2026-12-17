from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from coordinator.store import Store

if TYPE_CHECKING:
    from coordinator.runners import Runner, RunnerEvent, RunRequest, Session


def process_alive(pid: int) -> bool:
    """Report whether a process exists. An unreadable process counts as alive.

    shortcut: checks one process ID, so a reused ID keeps its slot until released
    by hand and commands that outlive their runner are missed. Track process groups
    if either happens in practice.
    """
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    # os.kill would terminate the process on Windows.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    synchronize, invalid_parameter, wait_timeout = 0x100000, 87, 258
    handle = kernel.OpenProcess(synchronize, False, pid)
    if not handle:
        return ctypes.get_last_error() != invalid_parameter
    try:
        return kernel.WaitForSingleObject(handle, 0) == wait_timeout
    finally:
        kernel.CloseHandle(handle)


def run_in_slot(
    store: Store,
    runner: Runner,
    request: RunRequest,
    role: str,
    *,
    poll: float = 1,
    started: Callable[[Session], None] | None = None,
    resume: str | None = None,
) -> Iterator[RunnerEvent]:
    """Wait for an execution slot, run the attempt, and free the slot once it stops."""
    attempt = request.attempt
    while not store.claim_slot(attempt, role, os.getpid(), process_alive):
        time.sleep(poll)
    process = None
    try:
        session = runner.start(request, resume)
        process = getattr(session, "process", None)
        if process is not None:
            store.record_runner(attempt, process.pid)
        if started is not None:
            started(session)
        yield from session.events()
    finally:
        if process is None or process.poll() is not None:
            store.release_slot(attempt)


def main() -> int:
    parser = argparse.ArgumentParser(description="List or release execution slots.")
    parser.add_argument("--db", type=Path, default=Path("agent-sdlc.sqlite3"))
    parser.add_argument(
        "--release",
        metavar="ATTEMPT",
        help="Free a slot after confirming that its execution has stopped.",
    )
    options = parser.parse_args()
    store = Store(options.db)
    store.reconcile_slots(process_alive)
    if options.release:
        store.release_slot(options.release, interrupted=True)
    for slot in store.active_slots():
        print(slot.attempt, slot.role, slot.state, slot.runner_pid or "no runner ID")
    return 0


if __name__ == "__main__":
    sys.exit(main())
