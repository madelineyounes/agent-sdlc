# Agent SDLC

Agent SDLC coordinates coding agents across your repositories. Give a workstream a goal, review the proposed plan, and follow the work from GitHub issue to verified change.

## Your workstream view

- **Needs you** shows design decisions, proposed GitHub issues, and review requests. Each card leads with the question, the recommendation, and what your choice would change. Open the linked design, diff, or evidence when you need more detail.
- **Issue board** shows Backlog, Ready, In progress, Waiting, Review, and Done. Cards link to GitHub issues and PRs and show which agent is working on them, what is blocked, and which checks passed.
- **Agents** shows each agent's task, model, status, and latest activity. Open a session to read the evidence, send guidance, or pause work. Up to eight agents can execute at once across all workstreams.

The [design draft](docs/design.md) covers the graph database, shared memory, model routing, and first delivery milestones. The [reference designs](docs/reference-designs.md) show which existing systems are worth trying and what to look for.

The [quality checks guide](docs/quality-checks.md) lists the CI checks and explains how to make them required on GitHub.

## Try the board prototype

From the repository root, serve the prototype with Python 3.12 and open `http://127.0.0.1:8080`.

```sh
python -m http.server 8080 --bind 127.0.0.1 --directory prototype
```

Open a card to see its linked issue and sample session. Approve the transcript design to move issue #5 to Ready. Edit and approve the proposed issue to try the review flow. The prototype uses sample data and GitHub issue links. All changes stay in the open demo tab.

The [runner adapter design](docs/runners.md) scopes the planned Cline, Codex, and Claude Code integrations.

Factory Droid's Workstreams are the starting point for a lead session you can steer and worker sessions you can open directly. [Factory Workstreams](https://docs.factory.com/workstreams/overview)
