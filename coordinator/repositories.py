"""Create a project's GitHub repository, and propose CI that runs its checks."""

import base64
import json
import os
import re
import subprocess  # nosec B404: Clones a repository with fixed Git arguments.
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from string import ascii_letters, digits, hexdigits
from urllib.parse import quote

from coordinator.github_links import (
    REPOSITORY_CHARS,
    PublishRejected,
    github_repository,
    open_draft_pull,
    require_token,
)
from coordinator.store import BoardTask, LibraryItem, RepositorySetup, SpecRevision

WORKFLOW_PATH = ".github/workflows/checks.yml"
BRANCH = "arachne/ci-checks"
# The same pinned versions as this repository's own workflows.
ACTIONS = {
    "checkout": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
    "python": "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
    "node": "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
}
STACKS = {
    "python": re.compile(
        r"\b(python3?|pytest|ruff|pip|unittest|mypy|uv|django|flask|fastapi)\b",
        re.IGNORECASE,
    ),
    "node": re.compile(
        r"\b(npm|npx|node|pnpm|yarn|vitest|jest|eslint|tsc|javascript|typescript"
        r"|react|vue|svelte)\b",
        re.IGNORECASE,
    ),
}
STARTERS = {
    "python": ({"name": "Unit tests", "command": "python -m unittest discover"},),
    "node": (
        {"name": "Install", "command": "npm ci"},
        {"name": "Tests", "command": "npm test"},
    ),
}
ADMINISTRATION = (
    "AGENT_SDLC_GITHUB_TOKEN can't create repositories. Give it the Administration"
    " write permission, then try again. Nothing was created."
)
WORKFLOWS = (
    "AGENT_SDLC_GITHUB_TOKEN can't add workflow files. Give it the Workflows"
    " permission, then try again. The approved workflow is kept here as a draft."
)
UNANSWERED = (
    "GitHub did not answer. Try again: Arachne finds what it already created"
    " instead of creating it twice."
)


def stack_of(*texts: str) -> tuple[str, ...]:
    """Name the stacks that commands or a spec mention, in a fixed order."""
    joined = "\n".join(texts)
    return tuple(name for name, words in STACKS.items() if words.search(joined))


def render_workflow(checks: list[dict], stack: tuple[str, ...], source: str) -> str:
    """Write a workflow that runs each check, following this repository's rules."""
    lines = [
        f"# Proposed by Arachne from {_one_line(source)}.",
        "# Each step runs a check the builder approved for this project.",
        "name: Checks",
        "",
        "on:",
        "  pull_request:",
        "  push:",
        "",
        "permissions: {}",
        "",
        "jobs:",
        "  checks:",
        "    name: Run the approved checks",
        "    runs-on: ubuntu-24.04",
        "    timeout-minutes: 15",
        "    permissions:",
        "      contents: read",
        "    steps:",
        f"      - uses: {ACTIONS['checkout']}",
        "        with:",
        "          persist-credentials: false",
    ]
    if "python" in stack:
        lines += [
            f"      - uses: {ACTIONS['python']}",
            "        with:",
            '          python-version: "3.12"',
        ]
    if "node" in stack:
        lines += [
            f"      - uses: {ACTIONS['node']}",
            "        with:",
            '          node-version: "22"',
            "          package-manager-cache: false",
        ]
    for check in checks:
        # JSON strings are valid YAML, so a name or command can't change the file.
        lines += [
            f"      - name: {json.dumps(check['name'])}",
            f"        run: {json.dumps(check['command'])}",
        ]
    return "\n".join(lines) + "\n"


def _one_line(text: str) -> str:
    return " ".join(text.split())[:200]


def proposals(
    spec: SpecRevision | None,
    tasks: tuple[BoardTask, ...],
    library: tuple[LibraryItem, ...],
    stack: tuple[str, ...] = (),
) -> list[dict]:
    """Offer workflows from approved task checks, Library templates, and the spec."""
    offers = []
    approved: dict[str, dict] = {}
    for task in tasks:
        for check in task.checks:
            if (
                check.required
                and check.approved
                and check.command
                and "${{" not in check.command
            ):
                approved.setdefault(
                    check.command, {"name": check.name, "command": check.command}
                )
    if approved:
        checks = list(approved.values())
        found = stack_of(*approved) or stack
        offers.append(
            _offer(
                "Approved task checks",
                "The same commands that gate verification here, so CI agrees.",
                checks,
                found,
            )
        )
    templates = [
        {"name": item.title, "command": item.detail}
        for item in library
        if item.kind == "check" and item.detail and "${{" not in item.detail
    ]
    if templates:
        found = stack_of(*(check["command"] for check in templates)) or stack
        offers.append(
            _offer(
                "Check templates in the Library",
                "Checks you saved to reuse across projects.",
                templates,
                found,
            )
        )
    from_spec = stack_of(spec.journey, spec.criteria) if spec else ()
    chosen = stack or from_spec
    if chosen:
        source = "the stack you chose" if stack else "the approved spec"
        offers.append(
            _offer(
                f"A starter for {' and '.join(_label(name) for name in chosen)}",
                f"Common checks for {source}. Edit them before you approve.",
                [check for name in chosen for check in STARTERS[name]],
                chosen,
            )
        )
    return offers


def _label(stack: str) -> str:
    return "Python" if stack == "python" else "Node"


def _offer(source: str, detail: str, checks: list[dict], stack) -> dict:
    return {
        "source": source,
        "detail": detail,
        "stack": list(stack),
        "checks": checks,
        "workflow": render_workflow(checks, tuple(stack), source),
    }


def readme(name: str, project: str) -> str:
    return (
        f"# {name}\n\nCreated by Arachne for the project {project}.\n"
        f"Checks run on every push and pull request: see `{WORKFLOW_PATH}`.\n"
    )


def preview(setup: RepositorySetup, project: str) -> dict:
    """Say what approving will do, before anything reaches GitHub."""
    repository = f"{setup.owner}/{setup.name}"
    if setup.kind == "new":
        visibility = "private" if setup.private else "public"
        return {
            "summary": f"Create the {visibility} repository {repository}"
            " with one first commit.",
            "files": [
                {"path": "README.md", "content": readme(setup.name, project)},
                {"path": WORKFLOW_PATH, "content": setup.workflow},
            ],
        }
    return {
        "summary": f"Add the workflow to {repository} on the branch {BRANCH}, and"
        " open a draft pull request. The default branch is not changed.",
        "files": [{"path": WORKFLOW_PATH, "content": setup.workflow}],
    }


ACTION_CHARS = frozenset(ascii_letters + digits + "_.-/")


def _pinned(action: str) -> bool:
    """Whether an action reference names its owner and repository and a full SHA."""
    name, _, sha = action.rpartition("@")
    owner, _, path = name.partition("/")
    return (
        len(sha) == 40
        and set(sha) <= set(hexdigits.lower())
        and bool(owner and path)
        and "/" not in owner
        and set(name) <= ACTION_CHARS
    )


def check_workflow(text: str) -> str:
    """Refuse a workflow that breaks the rules the proposal followed."""
    if len(text) > 20_000:
        raise ValueError("Keep the workflow under 20,000 characters.")
    lines = text.splitlines()
    if "permissions: {}" not in (line.rstrip() for line in lines):
        raise ValueError("Keep `permissions: {}` at the top of the workflow.")
    for line in lines:
        step = line.strip().removeprefix("-").lstrip()
        if step.startswith("uses:") and step[5:].split():
            action = step[5:].split()[0]
            if not _pinned(action):
                raise ValueError(f"Pin {action} to a full commit SHA.")
    if "timeout-minutes:" not in text:
        raise ValueError("Give each job a timeout-minutes.")
    return text


def owner_name(value: str) -> tuple[str, str]:
    owner, _, name = github_repository(value).partition("/")
    return owner, name


def _github(method: str, path: str, body: dict | None = None) -> tuple[int, object]:
    """Send one request with the token, and return the status and parsed body."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {require_token()}",
        "Content-Type": "application/json",
        "User-Agent": "Agent-SDLC",
    }
    try:
        with closing(HTTPSConnection("api.github.com", timeout=15)) as client:
            payload = json.dumps(body) if body is not None else None
            client.request(method, path, body=payload, headers=headers)
            response = client.getresponse()
            data = response.read()
    except (HTTPException, OSError) as error:
        raise ValueError(UNANSWERED) from error
    try:
        return response.status, json.loads(data) if data else None
    except ValueError:
        return response.status, None


def _expect(answer: tuple[int, object], *statuses: int) -> dict:
    status, body = answer
    if status in statuses and isinstance(body, dict):
        return body
    if status == 401:
        raise PublishRejected("GitHub did not accept AGENT_SDLC_GITHUB_TOKEN.")
    raise ValueError(f"GitHub returned an error (HTTP {status}). Try again.")


def owners() -> list[str]:
    """List the builder's account, then organizations they belong to."""
    user = _expect(_github("GET", "/user"), 200)
    status, orgs = _github("GET", "/user/orgs?per_page=100")
    names = [org["login"] for org in orgs if "login" in org] if status == 200 else []
    return [user["login"], *names]


def create(setup: RepositorySetup, project: str, claimed: bool) -> dict:
    """Create the repository with the workflow in its first commit.

    Each step looks before it writes, so a retry after a timeout carries on.
    Returns the fields to record: state, url and note.
    """
    repository = f"{setup.owner}/{setup.name}"
    status, found = _github("GET", f"/repos/{repository}")
    if status == 200 and claimed:
        return {
            "state": "approved",
            "note": f"{repository} already exists. Choose another name, or add its"
            " URL to the project to propose checks there.",
        }
    if status != 200:
        login = _expect(_github("GET", "/user"), 200)["login"]
        path = "/user/repos" if login == setup.owner else f"/orgs/{setup.owner}/repos"
        payload = {
            "name": setup.name,
            "private": setup.private,
            "auto_init": True,
            "description": f"Created by Arachne for {project}.",
        }
        status, found = _github("POST", path, payload)
        if status in (403, 404):
            return {"state": "approved", "note": ADMINISTRATION}
        if status == 422:
            return {
                "state": "approved",
                "note": f"GitHub would not create {repository}. The name may be"
                " taken or not allowed. Choose another name.",
            }
        found = _expect((status, found), 201)
    url = f"https://github.com/{repository}"
    branch = found.get("default_branch") or "main"
    status, ref = _github("GET", f"/repos/{repository}/git/ref/heads/{quote(branch)}")
    if status != 200 or not isinstance(ref, dict):
        raise ValueError(
            "GitHub is still preparing the repository. Try again in a moment."
        )
    head = ref["object"]["sha"]
    commit = _expect(_github("GET", f"/repos/{repository}/git/commits/{head}"), 200)
    tree = _expect(
        _github(
            "GET", f"/repos/{repository}/git/trees/{commit['tree']['sha']}?recursive=1"
        ),
        200,
    )
    if any(item.get("path") == WORKFLOW_PATH for item in tree.get("tree", [])):
        return {"state": "done", "url": url}
    entries = []
    for file in preview(setup, project)["files"]:
        blob = _expect(
            _github(
                "POST",
                f"/repos/{repository}/git/blobs",
                {"content": file["content"], "encoding": "utf-8"},
            ),
            201,
        )
        entries.append(
            {"path": file["path"], "mode": "100644", "type": "blob", "sha": blob["sha"]}
        )
    made = _expect(
        _github("POST", f"/repos/{repository}/git/trees", {"tree": entries}), 201
    )
    root = _expect(
        _github(
            "POST",
            f"/repos/{repository}/git/commits",
            {"message": "Start with CI checks", "tree": made["sha"], "parents": []},
        ),
        201,
    )
    # The first commit replaces the one GitHub made, so the workflow is in it.
    status, _ = _github(
        "PATCH",
        f"/repos/{repository}/git/refs/heads/{quote(branch)}",
        {"sha": root["sha"], "force": True},
    )
    if status in (403, 404, 422):
        return {"state": "blocked", "url": url, "note": WORKFLOWS}
    _expect((status, {}), 200)
    return {"state": "done", "url": url}


def propose_pull(setup: RepositorySetup) -> dict:
    """Put the workflow on its own branch and open a draft pull request."""
    repository = f"{setup.owner}/{setup.name}"
    details = _expect(_github("GET", f"/repos/{repository}"), 200)
    url = f"https://github.com/{repository}"
    status, _ = _github("GET", f"/repos/{repository}/git/ref/heads/{BRANCH}")
    if status != 200:
        default = quote(details["default_branch"])
        base = _expect(
            _github("GET", f"/repos/{repository}/git/ref/heads/{default}"), 200
        )
        status, _ = _github(
            "POST",
            f"/repos/{repository}/git/refs",
            {"ref": f"refs/heads/{BRANCH}", "sha": base["object"]["sha"]},
        )
        if status in (403, 404):
            raise PublishRejected(
                "AGENT_SDLC_GITHUB_TOKEN can't push branches to this repository."
                " Give it the Contents write permission, then try again."
            )
        _expect((status, {}), 201, 422)
    path = f"/repos/{repository}/contents/{WORKFLOW_PATH}"
    status, current = _github("GET", f"{path}?ref={quote(BRANCH, safe='')}")
    content = setup.workflow.encode()
    payload = {
        "message": "Add CI checks proposed by Arachne",
        "content": base64.b64encode(content).decode(),
        "branch": BRANCH,
    }
    if status == 200 and isinstance(current, dict):
        if base64.b64decode(current.get("content", "")) == content:
            payload = None
        else:
            payload["sha"] = current["sha"]
    if payload:
        status, _ = _github("PUT", path, payload)
        if status in (403, 404, 422):
            return {"state": "blocked", "url": url, "note": WORKFLOWS}
        _expect((status, {}), 200, 201)
    pull = open_draft_pull(
        repository,
        BRANCH,
        "Add CI checks",
        "Arachne proposes this workflow so the checks approved for this project"
        " also run in GitHub Actions.\n\nIt was approved in Arachne before this"
        " pull request opened.",
    )
    return {"state": "done", "url": url, "pull_url": pull}


def clone(source: str, root: Path, folder: str) -> Path:
    """Clone a repository into a new folder inside the allowed checkouts folder."""
    if not folder or folder.startswith(".") or not set(folder) <= REPOSITORY_CHARS:
        raise ValueError("Name the folder with letters, digits, '-', '_' or '.'.")
    # Links are resolved first, so a folder inside the root cannot lead out of it.
    allowed = os.path.join(os.path.realpath(root), "")
    path = os.path.realpath(os.path.join(allowed, folder))
    if not path.startswith(allowed):
        raise ValueError("The checkout must stay inside the checkouts folder.")
    if os.path.exists(path):
        raise ValueError(f"{path} already exists. Choose another folder name.")
    target = Path(path)
    try:
        subprocess.run(  # nosec B603 B607: Fixed Git arguments, no shell.
            ["git", "clone", "--quiet", "--", source, str(target)],
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("Cloning took too long. Try again.") from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or "").strip().splitlines()[-1:] or [""]
        raise ValueError(
            f"Git could not clone the repository. {detail[0]} Check that Git can"
            " sign in to GitHub on this computer."
        ) from error
    return target
