import os
import re
import subprocess  # nosec B404: Git runs with explicit arguments.
from contextlib import suppress
from pathlib import Path
from uuid import UUID


def git(repository: Path, *args: str) -> str:
    result = subprocess.run(  # nosec B603, B607: Git from PATH runs without a shell.
        ["git", "-c", f"core.hooksPath={os.devnull}", "-C", str(repository), *args],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Git worktree command failed.")
    return result.stdout.strip()


def contains(repository: Path, commit: str, ancestor: str) -> bool:
    """Tell whether a commit's history includes another commit."""
    try:
        git(repository, "merge-base", "--is-ancestor", ancestor, commit)
    except ValueError:
        return False
    return True


def changed_files(repository: Path, baseline: str, commit: str) -> tuple[str, ...]:
    """List what changed between two commits, such as "added app.py"."""
    words = {"A": "added", "D": "deleted"}
    options = ("--name-status", "--no-renames", "-z", "--end-of-options")
    fields = git(repository, "diff", *options, baseline, commit, "--").split("\0")
    pairs = zip(fields[::2], fields[1::2], strict=False)
    return tuple(f"{words.get(status, 'changed')} {path}" for status, path in pairs)


def allocate_worktree(
    repository: Path, root: Path, attempt: UUID, starting_commit: str
) -> Path:
    """Allocate a fresh detached checkout for one attempt at a full commit ID."""
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", starting_commit):
        raise ValueError("Select a full Git commit ID for the attempt.")
    repository = repository.resolve(strict=True)
    if git(repository, "cat-file", "-t", starting_commit) != "commit":
        raise ValueError("The starting object must be a Git commit.")
    root = root.resolve()
    source = Path(git(repository, "rev-parse", "--show-toplevel")).resolve()
    if root.is_relative_to(source):
        raise ValueError("Use a worktree root outside the source checkout.")
    root.mkdir(parents=True, exist_ok=True)
    worktree = root / str(attempt)
    try:
        worktree.mkdir()
    except FileExistsError as error:
        raise ValueError("This attempt already has a worktree directory.") from error
    try:
        git(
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
