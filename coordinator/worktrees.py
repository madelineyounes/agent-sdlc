import os
import re
import subprocess  # nosec B404: Git runs with explicit arguments.
from contextlib import suppress
from pathlib import Path
from uuid import UUID


def _git(repository: Path, *args: str) -> str:
    result = subprocess.run(  # nosec B603, B607: Git from PATH runs without a shell.
        ["git", "-c", f"core.hooksPath={os.devnull}", "-C", str(repository), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Git worktree command failed.")
    return result.stdout.strip()


def allocate_worktree(
    repository: Path, root: Path, attempt: UUID, starting_commit: str
) -> Path:
    """Allocate a fresh detached checkout for one attempt at a full commit ID."""
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", starting_commit):
        raise ValueError("Select a full Git commit ID for the attempt.")
    repository = repository.resolve(strict=True)
    if _git(repository, "cat-file", "-t", starting_commit) != "commit":
        raise ValueError("The starting object must be a Git commit.")
    root = root.resolve()
    source = Path(_git(repository, "rev-parse", "--show-toplevel")).resolve()
    if root.is_relative_to(source):
        raise ValueError("Use a worktree root outside the source checkout.")
    root.mkdir(parents=True, exist_ok=True)
    worktree = root / str(attempt)
    try:
        worktree.mkdir()
    except FileExistsError as error:
        raise ValueError("This attempt already has a worktree directory.") from error
    try:
        _git(
            repository,
            "worktree",
            "add",
            "--detach",
            "--",
            str(worktree),
            starting_commit,
        )
    except (OSError, ValueError):
        with suppress(OSError):
            worktree.rmdir()
        raise
    return worktree
