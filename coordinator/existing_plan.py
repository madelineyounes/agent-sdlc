"""Read what a GitHub repository already plans, and build on it in Arachne."""

from __future__ import annotations

import re
from base64 import b64decode
from binascii import Error as Base64Error
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit
from uuid import uuid4

from coordinator.candidates import SECRET_FILE
from coordinator.github_links import GitHubLink, github_repository, read_github
from coordinator.store import BoardTask, Source, spec_criteria

if TYPE_CHECKING:
    from coordinator.store import Project, SpecState, Store

DOCUMENT_LIMIT = 30
TEXT_LIMIT = 60_000
FILE_LIMIT = 500_000
ISSUE_PAGES = 5
TOPIC = "Existing plan"
PLANNING = re.compile(
    r"(^|[/_.-])(readme|roadmap|specs?|specification|design|plans?|planning"
    r"|architecture|adrs?|decisions?|prd|requirements|todo|backlog|vision"
    r"|proposals?|rfcs?|milestones?)([/_.-]|$)",
    re.IGNORECASE,
)
SKIPPED = re.compile(
    r"(^|/)(node_modules|vendor|third_party|dist|build|\.[^/]+)/", re.IGNORECASE
)
CHECKBOX = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(\S.*)$", re.MULTILINE)
BLOCKED_BY = re.compile(
    r"\b(?:blocked by|depends on)[: ]+((?:#\d+(?:,? and |, ?| )?)+)", re.IGNORECASE
)


def repository_name(value: str) -> str:
    """Accept a GitHub address or owner/name."""
    value = value.strip()
    if "://" in value:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc.lower() != "github.com":
            raise ValueError("Enter a GitHub repository address.")
        value = "/".join(url.path.strip("/").split("/")[:2])
    return github_repository(value.removesuffix(".git"))


def _rank(path: str) -> tuple[int, int, str]:
    """Put the README first, then files named for planning, then other docs."""
    if path.lower() == "readme.md":
        return 0, 0, path
    return (1 if PLANNING.search(path) else 2), path.count("/"), path


def planning_files(tree: list[dict]) -> list[dict]:
    """Choose the Markdown files likely to hold plans."""
    return sorted(
        (
            item
            for item in tree
            if item.get("type") == "blob"
            and item["path"].lower().endswith(".md")
            and (PLANNING.search(item["path"]) or item["path"].startswith("docs/"))
            and not SKIPPED.search(item["path"])
            and not SECRET_FILE.search(item["path"])
            and item.get("size", 0) <= FILE_LIMIT
        ),
        key=lambda item: _rank(item["path"]),
    )


def _heading(text: str, path: str) -> str:
    match = re.search(r"^#\s+(\S.*)$", text, re.MULTILINE)
    return (match[1].strip() if match else path)[:120]


def _document(repository: str, branch: str, item: dict) -> dict:
    blob = read_github(f"/repos/{repository}/git/blobs/{item['sha']}")
    text = b64decode(blob["content"]).decode("utf-8", "replace")
    path = quote(item["path"])
    return {
        "path": item["path"],
        "title": _heading(text, item["path"]),
        "url": f"https://github.com/{repository}/blob/{quote(branch)}/{path}",
        "text": text[:TEXT_LIMIT],
        "cut": len(text) > TEXT_LIMIT,
    }


def _open_issues(repository: str) -> tuple[list[dict], bool]:
    found = []
    for page in range(1, ISSUE_PAGES + 1):
        query = f"state=open&sort=created&direction=asc&per_page=100&page={page}"
        items = read_github(f"/repos/{repository}/issues?{query}")
        found += items
        if len(items) < 100:
            return found, False
    return found, True


def _issue(item: dict, repository: str) -> dict:
    number, pull = int(item["number"]), "pull_request" in item
    body = item.get("body") or ""
    return {
        "number": number,
        "title": item["title"],
        "url": f"https://github.com/{repository}/{'pull' if pull else 'issues'}/{number}",
        "body": body[:TEXT_LIMIT],
        "labels": [label["name"] for label in item.get("labels", ())],
        "milestone": (item.get("milestone") or {}).get("title", ""),
        "draft": bool(item.get("draft")),
        "done": sum(mark != " " for mark, _ in CHECKBOX.findall(body)),
        "steps": len(CHECKBOX.findall(body)),
    }


def read_plan(repository: str) -> dict:
    """Read a repository's planning documents, milestones, and open work."""
    try:
        details = read_github(f"/repos/{repository}")
        # A renamed repository answers with its new name.
        repository = github_repository(details["full_name"])
        branch = details["default_branch"]
        items, more_issues = _open_issues(repository)
        milestones = read_github(
            f"/repos/{repository}/milestones?state=all&per_page=100"
        )
        tree = {"tree": []}
        if details.get("size"):
            ref = quote(branch, safe="")
            tree = read_github(f"/repos/{repository}/git/trees/{ref}?recursive=1")
        files = planning_files(tree["tree"])
        with ThreadPoolExecutor(max_workers=6) as pool:
            documents = list(
                pool.map(
                    lambda item: _document(repository, branch, item),
                    files[:DOCUMENT_LIMIT],
                )
            )
        return {
            "repository": repository,
            "url": f"https://github.com/{repository}",
            "description": details.get("description") or "",
            "branch": branch,
            "read_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "documents": documents,
            "milestones": [
                {
                    "title": item["title"],
                    "description": item.get("description") or "",
                    "open": item["open_issues"],
                    "closed": item["closed_issues"],
                    "state": item["state"],
                    "due": (item.get("due_on") or "")[:10],
                }
                for item in milestones
            ],
            "issues": [_issue(i, repository) for i in items if "pull_request" not in i],
            "pulls": [_issue(i, repository) for i in items if "pull_request" in i],
            # What was left out, so a partial plan is never shown as complete.
            "more_documents": max(0, len(files) - DOCUMENT_LIMIT)
            + bool(tree.get("truncated")),
            "more_issues": more_issues,
        }
    except (AttributeError, Base64Error, KeyError, TypeError) as error:
        raise ValueError("GitHub sent a response Arachne could not read.") from error


def _criteria(issue: dict) -> list[str]:
    """Use an issue's unfinished checklist, or its title when it has none."""
    steps = CHECKBOX.findall(issue["body"])[:50]
    lines = [text.strip() for mark, text in steps if mark == " "]
    return [f"{line} (#{issue['number']})" for line in lines or [issue["title"]]]


def _chosen(plan: dict | None, numbers: list[int]) -> list[dict]:
    issues = {issue["number"]: issue for issue in (plan or {}).get("issues", ())}
    if not set(numbers) <= set(issues):
        raise ValueError("Read the plan again. One of these issues is not in it.")
    return [issues[number] for number in dict.fromkeys(numbers)]


def add_to_draft(
    store: Store,
    project: Project,
    revision: int | None,
    paths: list[str],
    numbers: list[int],
) -> SpecState:
    """Add chosen documents and issues to the spec draft. The builder approves it."""
    plan = store.github_plan(project.id)
    issues = _chosen(plan, numbers)
    documents = {item["path"]: item for item in (plan or {}).get("documents", ())}
    if not set(paths) <= set(documents):
        raise ValueError("Read the plan again. One of these documents is not in it.")
    if not issues and not paths:
        raise ValueError("Choose at least one document or issue.")
    latest = store.get_spec(project.id).latest
    # Notes and the spec share one source list, and saving a draft copies the notes'.
    _, saved = store.open_project(project.id)
    notes = saved.get("brainstorm")
    content = notes.content if notes else {"notes": "", "sources": []}
    sources = [Source(**source) for source in content["sources"]]
    known = {source.url for source in sources}
    added = [
        Source(item["title"], item["url"], TOPIC, claim)
        for item, claim in (
            *((documents[path], path[:240]) for path in dict.fromkeys(paths)),
            *((issue, f"Issue #{issue['number']}") for issue in issues),
        )
        if item["url"] not in known
    ]
    sources += [replace(source, title=source.title[:120]) for source in added]
    if len(sources) > 200:
        raise ValueError("A project can hold up to 200 sources.")
    criteria = latest.criteria if latest else ""
    present = set(spec_criteria(criteria).values())
    lines = [
        line for issue in issues for line in _criteria(issue) if line not in present
    ]
    text = "\n".join([*criteria.splitlines(), *lines])
    if len(text) > 20_000:
        raise ValueError("The spec is full. Choose fewer issues for one revision.")
    journey = latest.journey if latest else (plan or {}).get("description", "")
    state = store.save_spec(project, revision, journey, text, tuple(sources))
    if added:
        everything = {**content, "sources": [asdict(source) for source in sources]}
        version = notes.version if notes else 0
        store.save_document(project.id, "brainstorm", version, everything)
    return state


def _goal(body: str) -> str:
    """Use an issue's first plain paragraph."""
    text = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        if block.strip() and not re.match(r"\s*([#|>`~]|[-*+]\s|\d+[.)]\s)", block):
            return " ".join(block.split())[:2_000]
    return ""


def add_tasks(
    store: Store, project: str, revision: int, numbers: list[int]
) -> tuple[BoardTask, ...]:
    """Create a linked task for each chosen issue, with the prerequisites it names."""
    plan = store.github_plan(project)
    issues = _chosen(plan, numbers)
    milestones = {item["title"]: item["due"] for item in plan.get("milestones", [])}
    board = store.board_tasks(project, revision)
    linked = {
        link.url: task.id
        for task in board
        for link in task.github_links
        if link.kind == "issue"
    }
    approved = store.get_spec(project).approved
    criteria = spec_criteria(approved.criteria) if approved else {}
    created = {}
    for issue in issues:
        if issue["url"] in linked:
            continue
        mark = f"(#{issue['number']})"
        tags = {label.lower(): label[:40] for label in issue["labels"]}
        task = BoardTask(
            str(uuid4()),
            issue["title"][:120],
            tuple(tags.values()),
            (),
            False,
            goal=_goal(issue["body"]),
            criteria=tuple(key for key, text in criteria.items() if mark in text),
            milestone=issue.get("milestone") or "",
            milestone_due=milestones.get(issue.get("milestone"), ""),
        )
        store.save_board_task(project, revision, task, create=True)
        link = GitHubLink("issue", issue["url"], "open")
        store.save_github_links(project, revision, task.id, (link,))
        linked[issue["url"]] = task.id
        created[task.id] = (task, issue)
    for task, issue in created.values():
        base = issue["url"].rpartition("/")[0]
        for listed in BLOCKED_BY.findall(issue["body"]):
            for number in re.findall(r"\d+", listed):
                needed = linked.get(f"{base}/{number}")
                if needed is None or needed in (task.id, *task.prerequisites):
                    continue
                wanted = replace(task, prerequisites=(*task.prerequisites, needed))
                # Issues can block each other in a circle. A board cannot.
                with suppress(ValueError):
                    store.save_board_task(project, revision, wanted, create=False)
                    task = wanted
    return store.board_tasks(project, revision)
