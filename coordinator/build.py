"""Show work as agents write it, and how the project's files use each other."""

from __future__ import annotations

import ast
import os
import posixpath
import re
import subprocess  # nosec B404: Git runs with explicit arguments.
from collections import defaultdict
from contextlib import suppress
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from coordinator.attempts import last_candidate
from coordinator.verification import integration_commit
from coordinator.worktrees import git

if TYPE_CHECKING:
    from collections.abc import Iterable

    from coordinator.store import Attempt, BoardTask

# An attempt still writing, or paused on a question, has live changes to show.
LIVE = ("queued", "running", "needs_input", "paused")
DIFF_LIMIT = 200_000
NEW_FILE_LIMIT = 20_000
READ_LIMIT = 512_000
MAP_LIMIT = 3_000
PYTHON = (".py",)
SCRIPT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")
SCRIPT_IMPORT = re.compile(
    r"""(?:\bimport\s*(?:[^'"()]*?\bfrom\s*)?|\bexport\s[^'"]*?\bfrom\s*|"""
    r"""\bimport\s*\(\s*|\brequire\s*\(\s*)['"]([^'"\n]+)['"]"""
)
PATH_WORD = re.compile(r"[\w./-]+\.(?:py|m?js|cjs|jsx|tsx?)\b")


def readable(path: str) -> bool:
    # Git reads many files a line at a time, so a name with a line break is skipped.
    return path.endswith(PYTHON + SCRIPT) and "\n" not in path


def _numbers(value: str) -> int | None:
    return int(value) if value.isdigit() else None


def _inside(worktree: Path, path: str) -> Path | None:
    """Return a regular file in the worktree, never one reached through a link."""
    found = worktree / path
    with suppress(OSError):
        inside = found.resolve().is_relative_to(worktree.resolve())
        if inside and found.is_file() and not found.is_symlink():
            return found
    return None


def _read(file: Path, limit: int) -> str | None:
    with suppress(OSError):
        if file.stat().st_size > limit:
            return None
        data = file.read_bytes()
        if b"\0" not in data:
            return data.decode("utf-8", "replace")
    return None


def live_changes(worktree: Path, starting: str) -> dict:
    """List what an attempt has changed so far, saved or not, with the diff."""
    options = ("--no-renames", "-z", "--end-of-options", starting, "--")
    status = git(worktree, "diff", "--name-status", *options).split("\0")
    counts = git(worktree, "diff", "--numstat", *options).split("\0")
    words = {"A": "added", "D": "deleted"}
    files = {
        path: {"path": path, "status": words.get(code, "changed")}
        for code, path in zip(status[::2], status[1::2], strict=False)
    }
    for line in counts:
        added, _, rest = line.partition("\t")
        removed, _, path = rest.partition("\t")
        if path in files:
            files[path] |= {"added": _numbers(added), "removed": _numbers(removed)}
    diff_options = ("--no-color", "--no-ext-diff", "--no-textconv", "--end-of-options")
    diff = git(worktree, "diff", *diff_options, starting, "--")
    others = git(worktree, "ls-files", "-z", "--others", "--exclude-standard")
    for path in filter(None, others.split("\0")):
        file = _inside(worktree, path)
        text = _read(file, NEW_FILE_LIMIT) if file else None
        lines = text.splitlines() if text is not None else []
        files[path] = {
            "path": path,
            "status": "added",
            "added": len(lines),
            "removed": 0,
        }
        body = "".join(f"+{line}\n" for line in lines) if text is not None else ""
        shown = body or "Binary or large file not shown\n"
        diff += f"\ndiff --git a/{path} b/{path}\nnew file\n+++ b/{path}\n{shown}"
    return {
        "files": sorted(files.values(), key=lambda file: file["path"]),
        "diff": diff[:DIFF_LIMIT],
        "cut": len(diff) > DIFF_LIMIT,
    }


def _python_imports(path: str, text: str, known: set[str]) -> set[str]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    package = posixpath.dirname(path).split("/") if "/" in path else []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package[: len(package) - node.level + 1]
                base = ".".join([*parent, base] if base else parent)
            names += [base] + [
                f"{base}.{alias.name}" if base else alias.name for alias in node.names
            ]
    found = set()
    for name in filter(None, names):
        stem = name.replace(".", "/")
        for root in ("", "src/"):
            for option in (f"{root}{stem}.py", f"{root}{stem}/__init__.py"):
                if option in known and option != path:
                    found.add(option)
    return found


def _script_imports(path: str, text: str, known: set[str]) -> set[str]:
    found = set()
    for spec in SCRIPT_IMPORT.findall(text):
        if not spec.startswith((".", "/")):
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
        target = target.lstrip("/")
        options = [target, *(target + ext for ext in SCRIPT)]
        options += [f"{target}/index{ext}" for ext in SCRIPT]
        # TypeScript imports name the compiled file, such as ./store.js for store.ts.
        stem, ext = posixpath.splitext(target)
        if ext in SCRIPT:
            options += [stem + other for other in SCRIPT]
        match = next((option for option in options if option in known), None)
        if match and match != path:
            found.add(match)
    return found


def imports(path: str, text: str, known: set[str]) -> set[str]:
    """Return the project files that one file imports."""
    if path.endswith(PYTHON):
        return _python_imports(path, text, known)
    return _script_imports(path, text, known)


def services(text: str) -> set[str]:
    found = set()
    for match in re.findall(r"https?://[^\s'\"<>`]+", text):
        try:
            host = urlsplit(match).hostname
        except ValueError:
            continue
        if host and re.fullmatch(r"[a-zA-Z0-9.-]+", host) and "." in host:
            found.add(f"service:{host.lower()}")
    return found


def _blobs(repository: Path, commit: str, paths: list[str]) -> dict[str, str]:
    """Read many files at one commit in a single Git call."""
    request = "".join(f"{commit}:{path}\n" for path in paths).encode()
    result = subprocess.run(  # nosec B603, B607: Git from PATH runs without a shell.
        [
            "git",
            "-c",
            f"core.hooksPath={os.devnull}",
            "-C",
            str(repository),
            "cat-file",
            "--batch",
        ],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        input=request,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise ValueError("Git could not read the project's files.")
    output, at, texts = result.stdout, 0, {}
    for path in paths:
        end = output.index(b"\n", at)
        header = output[at:end].split()
        at = end + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        data = output[at : at + size]
        at += size + 1
        if size <= READ_LIMIT and b"\0" not in data:
            texts[path] = data.decode("utf-8", "replace")
    return texts


def _mentions(task: BoardTask) -> set[str]:
    words = " ".join((task.title, task.goal, *task.criteria))
    return {word.strip("./") for word in PATH_WORD.findall(words)}


def _changed(attempt: Attempt) -> Iterable[str]:
    for entry in attempt.result.files if attempt.result else ():
        yield entry.partition(" ")[2]


class Build:
    """Read live worktrees each time, and keep each commit's file map once."""

    def __init__(self):
        self.lock = Lock()
        self.maps: dict[tuple[str, str], tuple[dict[str, set[str]], int, bool]] = {}

    def _base(self, repository: Path, project: str) -> tuple[str, str]:
        combined = integration_commit(repository, project)
        if combined:
            return combined, "approved work"
        return git(repository, "rev-parse", "--verify", "HEAD^{commit}"), "the checkout"

    def _map(
        self, repository: Path, commit: str
    ) -> tuple[dict[str, set[str]], int, bool]:
        key = (str(repository), commit)
        with self.lock:
            if key in self.maps:
                return self.maps[key]
        listed = git(repository, "ls-tree", "-r", "-z", "--name-only", commit).split(
            "\0"
        )
        listed = [path for path in listed if path]
        paths = [path for path in listed if readable(path)]
        cut = len(paths) > MAP_LIMIT
        paths = paths[:MAP_LIMIT]
        known = set(paths)
        texts = _blobs(repository, commit, paths) if paths else {}
        graph = {
            path: imports(path, texts.get(path, ""), known)
            | services(texts.get(path, ""))
            for path in paths
        }
        for service in {
            link
            for links in graph.values()
            for link in links
            if link.startswith("service:")
        }:
            graph[service] = set()
        found = (graph, len(listed) - len(paths), cut)
        with self.lock:
            # Keep a few recent commits, such as one per open project.
            if len(self.maps) >= 8:
                self.maps.pop(next(iter(self.maps)))
            self.maps[key] = found
        return found

    def describe(
        self,
        checkout: str,
        project: str,
        tasks: tuple[BoardTask, ...],
        *,
        commit: str = "",
    ) -> dict:
        if not checkout:
            return {
                "available": False,
                "why": "Set the project's local checkout first.",
            }
        repository = Path(checkout)
        try:
            base, label = (
                (commit, "candidate") if commit else self._base(repository, project)
            )
            graph, unread, cut = self._map(repository, base)
        except (OSError, ValueError) as error:
            return {
                "available": False,
                "why": f"Arachne could not read the code: {error}",
            }
        graph = {path: set(uses) for path, uses in graph.items()}
        states: dict[str, dict] = defaultdict(
            lambda: {"attempts": [], "planned": [], "from": []}
        )
        attempts, touched = [], defaultdict(list)
        written: dict[str, list[Path]] = defaultdict(list)
        for task in tasks:
            live = [attempt for attempt in task.attempts if attempt.status in LIVE]
            for attempt in live:
                worktree = Path(attempt.worktree) if attempt.worktree else None
                if not worktree or not worktree.is_dir() or not attempt.starting_commit:
                    continue
                try:
                    changes = live_changes(worktree, attempt.starting_commit)
                except (OSError, ValueError):
                    continue
                attempts.append({"attempt": attempt.id, "task": task.id, **changes})
                for file in changes["files"]:
                    path = file["path"]
                    touched[path].append(attempt.id)
                    states[path]["attempts"].append(attempt.id)
                    paused = attempt.status in ("paused", "needs_input")
                    if not paused or states[path].get("state") not in (
                        "editing",
                        "new",
                    ):
                        states[path]["state"] = (
                            "paused"
                            if paused
                            else "new"
                            if file["status"] == "added"
                            else "editing"
                        )
                    if not commit and readable(path) and file["status"] != "deleted":
                        graph.setdefault(path, set())
                        written[path].append(worktree)
            changed = {path for attempt in task.attempts for path in _changed(attempt)}
            for path in changed:
                states[path]["from"].append(task.id)
            candidate = (
                last_candidate(task)
                if not commit and not task.done and not live
                else None
            )
            if candidate:
                with suppress(OSError, ValueError):
                    candidate_graph, _, _ = self._map(
                        repository, candidate.result.commit
                    )
                    for path in changed & candidate_graph.keys() - graph.keys():
                        graph[path] = set(candidate_graph[path])
                        states[path]["state"] = "review"
            if not task.done and not live:
                for path in _mentions(task):
                    states[path]["planned"].append(task.id)
                    if not commit and readable(path):
                        graph.setdefault(path, set())
        # Read live files once every new file is known, so links between them show.
        known = set(graph)
        for path, worktrees in written.items():
            found = set()
            for worktree in worktrees:
                source = _inside(worktree, path)
                text = _read(source, READ_LIMIT) if source else None
                found |= (
                    imports(path, text, known) | services(text)
                    if text is not None
                    else graph[path]
                )
            graph[path] = found
        for service in {
            link
            for links in graph.values()
            for link in links
            if link.startswith("service:")
        }:
            graph.setdefault(service, set())
        files = []
        for path in sorted(graph):
            state = states.get(path, {})
            marked = (
                "service"
                if path.startswith("service:")
                else state.get("state") or ("planned" if state.get("planned") else "")
            )
            files.append(
                {
                    "path": path,
                    "uses": sorted(graph[path] & graph.keys()),
                    "state": marked,
                    "attempts": state.get("attempts", []),
                    "planned": state.get("planned", []),
                    "from": state.get("from", []),
                }
            )
        overlaps = [
            {"path": path, "attempts": found}
            for path, found in sorted(touched.items())
            if len(found) > 1
        ]
        return {
            "available": True,
            "base": base,
            "label": label,
            "attempts": attempts,
            "overlaps": overlaps,
            "map": {"files": files, "unread": unread, "cut": cut},
        }
