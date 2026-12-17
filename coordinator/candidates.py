from __future__ import annotations

import re
from pathlib import Path

from coordinator.github_links import github_repository, open_draft_pull, require_token
from coordinator.store import Attempt, AttemptResult, BoardTask
from coordinator.worktrees import changed_files, git

# Checked by name only, so nothing here opens a file that may hold a secret.
SECRET_FILE = re.compile(
    r"(^|/)("
    r"\.env(?!\.(example|sample|template)$)(\.[^/]*)?|\.netrc|\.npmrc|\.pypirc"
    r"|[^/]*\.(pem|key|p12|pfx|keystore)|id_(rsa|dsa|ecdsa|ed25519)"
    r"|[^/]*(credentials?|service[-_]account)[^/]*\.json"
    r"|(\.ssh|\.aws|\.gcp|secrets)/.*)$",
    re.IGNORECASE,
)


def _names(output: str) -> set[str]:
    return {name for name in re.split(r"[\0\n]", output) if name}


def _added_files(worktree: Path, starting: str) -> set[str]:
    """List every file the attempt added, even one a later commit removed."""
    options = ("--diff-filter=A", "--no-renames", "--name-only", "-z")
    return (
        _names(git(worktree, "ls-files", "--others", "--exclude-standard", "-z"))
        | _names(git(worktree, "diff", "--cached", *options, starting))
        | _names(git(worktree, "log", "--format=", *options, f"{starting}..HEAD"))
    )


def _branch_name(attempt: Attempt, title: str, issue: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    number = f"issue-{issue.rsplit('/', 1)[-1]}" if issue else ""
    return "/".join(["arachne", "-".join(filter(None, (number, slug, attempt.id[:8])))])


def issue_url(task: BoardTask) -> str:
    return next((link.url for link in task.github_links if link.kind == "issue"), "")


def collect(
    task: BoardTask, attempt: Attempt, allowed: tuple[str, ...] = ()
) -> AttemptResult:
    """Commit what an attempt left in its worktree and name a branch for it."""
    worktree, starting = Path(attempt.worktree), attempt.starting_commit
    try:
        head = git(worktree, "rev-parse", "HEAD")
        if git(worktree, "merge-base", starting, head) != starting:
            raise ValueError("The runner moved away from the starting commit.")
        added = _added_files(worktree, starting)
        held = sorted(filter(SECRET_FILE.search, added - set(allowed)))
        if held:
            return AttemptResult("held", files=tuple(held))
        if git(worktree, "status", "--porcelain"):
            issue = issue_url(task)
            message = f"{task.title}\n\nArachne attempt {attempt.id}"
            if issue:
                message += f"\nRefs {issue}"
            git(worktree, "add", "--all")
            git(worktree, "commit", "--no-gpg-sign", "-m", message)
        commit = git(worktree, "rev-parse", "HEAD")
        files = changed_files(worktree, starting, commit)
        if not files:
            return AttemptResult("no changes")
        branch = _branch_name(attempt, task.title, issue_url(task))
        git(worktree, "branch", "--force", branch, commit)
    except (OSError, ValueError) as error:
        return AttemptResult("error", note=str(error)[:500])
    return AttemptResult("candidate", branch, commit, files)


def _origin(checkout: Path) -> str:
    url = git(checkout, "remote", "get-url", "origin")
    match = re.fullmatch(
        r"(?:https://(?:[^/@]*@)?github\.com/|(?:ssh://)?git@github\.com[:/])"
        r"([^/]+/[^/]+?)(?:\.git)?/?",
        url,
    )
    if match is None:
        raise ValueError("The checkout's origin is not a GitHub repository.")
    return github_repository(match[1])


def publish(checkout: Path, task: BoardTask, result: AttemptResult) -> str:
    """Push a candidate's branch and open a draft pull request for it."""
    require_token()
    repository = _origin(checkout)
    git(checkout, "push", "origin", f"{result.commit}:refs/heads/{result.branch}")
    lines = [task.goal, *(f"- {name}" for name in result.files[:50])]
    issue = issue_url(task)
    if issue:
        lines.append(f"\nRefs {issue}")
    body = "\n".join(line for line in lines if line)
    return open_draft_pull(repository, result.branch, task.title, body)
