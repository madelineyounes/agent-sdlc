import json
import os
import re
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit


@dataclass(frozen=True)
class GitHubLink:
    kind: str
    url: str
    status: str
    stale: bool = False


def github_link(value: str, kind: str) -> GitHubLink:
    url = urlsplit(value.strip())
    segment = "issues" if kind == "issue" else "pull"
    label = "issue" if kind == "issue" else "pull request"
    pattern = rf"/([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)/{segment}/([1-9][0-9]*)/?"
    if url.scheme != "https" or url.netloc.lower() != "github.com":
        raise ValueError(f"Enter a GitHub {label} URL.")
    match = re.fullmatch(pattern, url.path)
    if not match:
        raise ValueError(f"Enter a GitHub {label} URL.")
    repo, number = match.groups()
    if repo.split("/")[1] in {".", ".."}:
        raise ValueError(f"Enter a GitHub {label} URL.")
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
