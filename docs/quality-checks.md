# Quality checks

CI runs on every push, pull requests to `main`, and merge queue checks. The weekly run checks for advisories even when the code stays the same. The `ci-required` check passes only when both Python runners, the repository security job, and CodeQL succeed.

| Area | Checks |
| --- | --- |
| Python on Linux and Windows | Ruff lint and format, unit tests, Bandit, dependency consistency, and pip-audit |
| GitHub Actions | actionlint syntax and expression checks, zizmor security checks, and actions pinned by commit SHA |
| Code scanning | CodeQL analyzes Python and JavaScript and waits for GitHub to process its reports |
| Board prototype | Node.js checks JavaScript syntax and runs the board tests with 80% line and function coverage and 70% branch coverage |
| Pull requests | Commit subjects, diff whitespace, and the issue reference in the description |
| Secrets | Gitleaks scans the checkout and commit history with redacted findings |
| Dependency upkeep | Dependabot proposes updates to Python packages and GitHub Actions |

The current tests verify the design's internal links, the routing example, and the prototype's approval behavior. Run the board tests locally with `node --test tests/board.test.mjs`. Keep Python application dependencies in `requirements.txt` so CI installs and audits them. Add build and integration tests to the required check as those features land.

Ready PRs from branches in this repository are squash-merged after `ci-required` passes for the current head commit. Drafts wait until they are marked ready, which starts a fresh CI run. Fork PRs use manual review and merging. GitHub's branch rules still apply to automatic merges.

The merge workflow runs from the default branch and uses GitHub metadata to resolve the PR and checked commit. It checks the current PR description using the validator from the default branch before merging. Use `Closes #N` for completed issue work, `Refs #N` for partial work, or `No issue:` with a reason. Create issue-backed branches from the issue's **Development** section.

## Run the Python checks locally

Use Python 3.12 in a virtual environment. If `requirements.txt` exists, install it alongside the CI requirements and add it to the audit command.

```sh
python -m pip install -r requirements-ci.txt
python -m pip check
ruff check .
ruff format --check .
python -m unittest discover -s tests -v
bandit -r .
pip-audit --strict -r requirements-ci.txt
```

## Make CI required on GitHub

1. Publish the repository and wait for the first CI run so GitHub knows the `ci-required` check and has processed CodeQL results.
2. In **Settings > Rules > Rulesets**, import [the main branch ruleset](../.github/rulesets/main.json). Set **GitHub Actions** as the expected source for `ci-required`.
3. Confirm the ruleset is active. Open a test PR with a deliberate formatting failure and check that its failed run blocks merging. Fix the failure and check that CI passes. The ruleset also requires pull requests to be current with `main`, requires review threads to be resolved, and blocks direct pushes, force pushes, and branch deletion.

Repository administrators activate rulesets in GitHub. Select [GitHub push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) where available to block detected secrets before a push enters Git history. Gitleaks runs after GitHub receives a push. [Importing GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/managing-rulesets-for-a-repository)

Review changes to workflows, scanner settings, and this ruleset as build policy changes. The starter ruleset supports solo contributions. If another maintainer can review, use required code-owner review for CI policy files so a contributor cannot weaken their own checks without review. [GitHub ruleset review options](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
