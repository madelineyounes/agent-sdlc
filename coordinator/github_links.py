import json
import os
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from string import ascii_letters, digits
from urllib.parse import quote, urlsplit


@dataclass(frozen=True)
class GitHubLink:
    kind: str
    url: str
    status: str
    stale: bool = False


PUBLICATION_MARKER = "agent-sdlc-publication:"
OWNER_CHARS = frozenset(ascii_letters + digits + "-")
REPOSITORY_CHARS = OWNER_CHARS | frozenset("_.")


class PublishRejected(ValueError):
    pass


def github_repository(value: str) -> str:
    owner, separator, name = value.partition("/")
    if (
        not separator
        or not owner
        or not name
        or name in {".", ".."}
        or not set(owner) <= OWNER_CHARS
        or not set(name) <= REPOSITORY_CHARS
    ):
        raise ValueError("Enter a GitHub repository as owner/name.")
    return value


def _publication_marker(key: str) -> str:
    return f"<!-- {PUBLICATION_MARKER}{key} -->"


def require_token() -> str:
    token = os.environ.get("AGENT_SDLC_GITHUB_TOKEN")
    if not token:
        raise PublishRejected("Set AGENT_SDLC_GITHUB_TOKEN to publish on GitHub.")
    return token


def _issue_request(method: str, path: str, body: dict | None = None):
    token = os.environ.get("AGENT_SDLC_GITHUB_TOKEN")
    if method == "POST":
        token = require_token()
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "Agent-SDLC",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with closing(HTTPSConnection("api.github.com", timeout=5)) as client:
        payload = json.dumps(body) if body is not None else None
        client.request(method, path, body=payload, headers=headers)
        response = client.getresponse()
        expected = 201 if method == "POST" else 200
        if method == "POST" and response.status in (400, 401, 403, 404, 410, 422, 429):
            raise PublishRejected(
                f"GitHub rejected the request (HTTP {response.status})."
            )
        return json.load(response) if response.status == expected else None


def read_github(path: str):
    """Read one GitHub API page, and say what to do when it cannot be read."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Agent-SDLC"}
    token = os.environ.get("AGENT_SDLC_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with closing(HTTPSConnection("api.github.com", timeout=15)) as client:
            client.request("GET", path, headers=headers)
            response = client.getresponse()
            if response.status == 200:
                return json.load(response)
            limited = response.getheader("X-RateLimit-Remaining") == "0"
    except (HTTPException, OSError, ValueError) as error:
        raise ValueError("GitHub could not be reached. Try again.") from error
    if limited or response.status == 429:
        raise ValueError(
            "GitHub's request limit was reached. Try again later, or set"
            " AGENT_SDLC_GITHUB_TOKEN for a higher limit."
        )
    if response.status == 401:
        raise ValueError("GitHub did not accept AGENT_SDLC_GITHUB_TOKEN.")
    if response.status in (301, 403, 404):
        raise ValueError(
            "GitHub could not find that repository. Check its name. If it is private,"
            " start Arachne with an AGENT_SDLC_GITHUB_TOKEN that can read it."
        )
    raise ValueError(f"GitHub returned an error (HTTP {response.status}).")


def _published_url(item: dict, repository: str) -> str | None:
    number = item.get("number")
    if type(number) is int and number > 0:
        return f"https://github.com/{repository}/issues/{number}"
    return None


def create_github_issue(repo: str, title: str, body: str, key: str) -> str | None:
    payload = {"title": title, "body": f"{body}\n\n{_publication_marker(key)}"}
    try:
        item = _issue_request("POST", f"/repos/{repo}/issues", payload)
    except PublishRejected:
        raise
    except (HTTPException, OSError, ValueError):
        return None
    return _published_url(item, repo) if isinstance(item, dict) else None


def open_draft_pull(repo: str, branch: str, title: str, body: str) -> str:
    """Open a draft pull request, or return the one this branch already has."""
    owner = repo.partition("/")[0]
    try:
        # Look first, because an earlier request may have timed out after it worked.
        query = f"head={quote(f'{owner}:{branch}', safe='')}&state=all"
        pulls = _issue_request("GET", f"/repos/{repo}/pulls?{query}")
        if not pulls:
            details = _issue_request("GET", f"/repos/{repo}")
            payload = {
                "title": title,
                "head": branch,
                "base": details["default_branch"],
                "body": body,
                "draft": True,
            }
            pulls = [_issue_request("POST", f"/repos/{repo}/pulls", payload)]
        number = pulls[0]["number"]
    except PublishRejected:
        raise
    except (HTTPException, KeyError, OSError, TypeError, ValueError) as error:
        raise ValueError(
            "The branch was pushed, but GitHub did not confirm the pull request."
            " Try again to find or open it."
        ) from error
    return f"https://github.com/{repo}/pull/{int(number)}"


def find_published_issue(repo: str, key: str) -> str | None:
    marker = _publication_marker(key)
    page = 1
    while True:
        query = f"state=all&sort=created&direction=desc&per_page=100&page={page}"
        try:
            items = _issue_request("GET", f"/repos/{repo}/issues?{query}")
        except (HTTPException, OSError, ValueError):
            return None
        if not isinstance(items, list):
            return None
        for item in items:
            if (
                isinstance(item, dict)
                and "pull_request" not in item
                and isinstance(item.get("body"), str)
                and marker in item["body"]
            ):
                return _published_url(item, repo)
        if len(items) < 100:
            return None
        page += 1


def github_link(value: str, kind: str) -> GitHubLink:
    url = urlsplit(value.strip())
    segment = "issues" if kind == "issue" else "pull"
    label = "issue" if kind == "issue" else "pull request"
    parts = url.path.removeprefix("/").removesuffix("/").split("/")
    if url.scheme != "https" or url.netloc.lower() != "github.com" or len(parts) != 4:
        raise ValueError(f"Enter a GitHub {label} URL.")
    owner, name, collection, number = parts
    if collection != segment or not number.isascii() or not number.isdecimal():
        raise ValueError(f"Enter a GitHub {label} URL.")
    if number.startswith("0"):
        raise ValueError(f"Enter a GitHub {label} URL.")
    repo = github_repository(f"{owner}/{name}")
    return GitHubLink(kind, f"https://github.com/{repo}/{segment}/{number}", "")


def sync_github_link(link: GitHubLink) -> GitHubLink:
    parts = urlsplit(link.url).path.strip("/").split("/")
    owner, repo, _, number = parts
    collection = "issues" if link.kind == "issue" else "pulls"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Agent-SDLC",
    }
    token = os.environ.get("AGENT_SDLC_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with closing(HTTPSConnection("api.github.com", timeout=5)) as client:
            client.request(
                "GET", f"/repos/{owner}/{repo}/{collection}/{number}", headers=headers
            )
            response = client.getresponse()
            if response.status != 200:
                return GitHubLink(link.kind, link.url, "", stale=True)
            data = json.load(response)
        state = data.get("state")
        if state in ("open", "closed") and "pull_request" not in data:
            if link.kind == "pull" and data.get("merged"):
                state = "merged"
            elif link.kind == "pull" and state == "open" and data.get("draft"):
                state = "draft"
            return GitHubLink(link.kind, link.url, state)
    except (AttributeError, HTTPException, OSError, ValueError):
        pass
    return GitHubLink(link.kind, link.url, "", stale=True)
