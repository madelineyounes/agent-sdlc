import argparse
import json
import re
from pathlib import Path


MARKDOWN_BLOCKS = re.compile(r"<!--.*?(?:-->|\Z)|^ {0,3}(\x60{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)",
                             re.MULTILINE | re.DOTALL)
ISSUE_LINK = re.compile(r" {0,3}(?:[-*+] +)?(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?|refs)"
                        r"(?:[ \t]*:[ \t]*|[ \t]+)(?:[\w-]+/[\w.-]+)?#[1-9][0-9]*[ \t]*", re.IGNORECASE)
NO_ISSUE = re.compile(r" {0,3}(?:[-*+] +)?No issue:[ \t]*\S.*", re.IGNORECASE)


def issue_link_error(body):
    lines = MARKDOWN_BLOCKS.sub("\n", body or "").splitlines()
    linked = any(ISSUE_LINK.fullmatch(line) for line in lines)
    exceptions = sum(NO_ISSUE.fullmatch(line) is not None for line in lines)
    if linked and exceptions:
        return "Use issue links or a No issue reason, not both."
    if not linked and exceptions != 1:
        return "Add Closes #N for completed work, Refs #N for partial work, or No issue: followed by a reason."
    return None


def main():
    parser = argparse.ArgumentParser(description="Check how a PR relates to GitHub issues.")
    parser.add_argument("document", type=Path)
    payload = json.loads(parser.parse_args().document.read_bytes())
    if error := issue_link_error(payload.get("pull_request", payload).get("body")):
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
