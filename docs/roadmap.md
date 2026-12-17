# Arachne delivery roadmap

The goal is to take one personal project from a sketch to a verified prototype. The [product specification](spec.md) defines that experience. This roadmap orders the work by what each milestone must prove.

## Starting point

The existing prototype shows the decision inbox, GitHub-linked board, and agent sessions using sample data. It can show the effect of approving a design or issue proposal within the demo. Use it to test the interaction as the coordinator and real integrations are added. [Board prototype issue](https://github.com/madelineyounes/agent-sdlc/issues/4)

## Milestones

| Milestone | Build | Implementation issues | Exit check |
| --- | --- | --- | --- |
| 1. Save an idea and approve a spec | Add a project home with **New project** and **Open project**, a saved sketch with notes and links, an editable spec revision, and a decision record. Use a small local store to test the data model. | [Project workspace #25](https://github.com/madelineyounes/agent-sdlc/issues/25), [Brainstorm notes and sources #26](https://github.com/madelineyounes/agent-sdlc/issues/26), [Persistence #5](https://github.com/madelineyounes/agent-sdlc/issues/5), [Spec revisions and approval #27](https://github.com/madelineyounes/agent-sdlc/issues/27) | Create a project, save a sketch and source, approve a spec, restart, and retrieve the approved revision and its source. Edit the spec and see what needs review. |
| 2. Turn the spec into work | Add task drafts with acceptance criteria, tags, dependencies, Kanban, and a dependency graph. Implement approvals, **Enhance** previews for human-written tasks, GitHub issue publication, and issue-linked branches. | [Board and dependency graph #28](https://github.com/madelineyounes/agent-sdlc/issues/28), [Task tagging #20](https://github.com/madelineyounes/agent-sdlc/issues/20), [Task draft enhancements #30](https://github.com/madelineyounes/agent-sdlc/issues/30), [GitHub sync #11](https://github.com/madelineyounes/agent-sdlc/issues/11) | Show two ready tasks and one blocked task. Fix a dependency cycle before approval. Refine a draft, publish it once, and confirm the same GitHub issue reappears after a simulated timeout and retry. |
| 3. Build and verify the first prototype | Prove the adapter contract with a scripted runner, then connect Codex as the first live runner. Add isolated worktrees, capped execution, recoverable handoffs, **Needs you**, and a fixed-commit verifier. Export a captured run to Pomona. | [Runner contract #6](https://github.com/madelineyounes/agent-sdlc/issues/6), [Worktree isolation #7](https://github.com/madelineyounes/agent-sdlc/issues/7), [Recoverable handoffs #10](https://github.com/madelineyounes/agent-sdlc/issues/10), [Candidate verification #29](https://github.com/madelineyounes/agent-sdlc/issues/29) | Run two independent tasks. Pause one for a decision, restart, and resume it without relaunching the other. Reject a failed candidate and launch the corrected verified prototype. Check the report and commit agree. |
| 4. Improve sketching, research, and learning | Expand the canvas with connectors and AI cleanup previews. Add topic-grouped research with references and a Learn view backed by the decision log. Apply the visual identity to the screens used in the pilot. | [Research sources #31](https://github.com/madelineyounes/agent-sdlc/issues/31), [Sketching canvas #32](https://github.com/madelineyounes/agent-sdlc/issues/32), [Learn view #16](https://github.com/madelineyounes/agent-sdlc/issues/16), [Visual design #18](https://github.com/madelineyounes/agent-sdlc/issues/18), [Arachne naming #15](https://github.com/madelineyounes/agent-sdlc/issues/15) | Tidy and undo a sketch while preserving the builder's ideas. Follow a spec claim to its source and an implemented choice to the decision and commit. |
| 5. Compare runners and choose routes | Run the same task through a second compatible harness. Test Omnigent or a direct adapter against the same contract. Add local and hosted model policies and record observed quality, cost, and latency. | [Meta-harness #24](https://github.com/madelineyounes/agent-sdlc/issues/24), [Routing #12](https://github.com/madelineyounes/agent-sdlc/issues/12), [Cross-runner pilot #13](https://github.com/madelineyounes/agent-sdlc/issues/13), [Cline adapter #8](https://github.com/madelineyounes/agent-sdlc/issues/8), [Claude Code adapter #9](https://github.com/madelineyounes/agent-sdlc/issues/9) | Replay the captured trace from each runner in Pomona against identical checks. Show that a local-only project waits when its route is unavailable. Compare the workstream with the single-session baseline. |
| 6. Run away from the desk | Add a cloud execution host and a responsive monitoring view for local and cloud attempts. Add decision replies or session controls after their permissions and recovery behavior are proven. | [Cloud runner #23](https://github.com/madelineyounes/agent-sdlc/issues/23), [Phone access #17](https://github.com/madelineyounes/agent-sdlc/issues/17) | Run one cloud task, see it alongside a local run on a phone, inspect a waiting decision, and recover cleanly from a disconnected host. |

Milestones 1 to 3 deliver the pilot. Start with one repository and a small result that can be launched locally. The second runner, richer routing, and cloud execution build on the same task, decision, and evidence records.

## First implementation tickets

1. **Create and reopen a project.** Save a project ID, name, and optional repository link. Reload and verify that two projects with the same name keep separate records. [Project workspace #25](https://github.com/madelineyounes/agent-sdlc/issues/25)
2. **Approve a spec revision.** Save an editable revision with one user journey and acceptance criteria. Approve it and show the decision and source beside it. Editing the approved content creates a new revision.
3. **Show the next tasks and why they wait.** Derive a board and graph from one saved task list. Test two eligible tasks, a blocked dependency, and a cycle the builder can correct.
4. **Prove one verified attempt.** Run a scripted attempt against a fixed commit, show a failing check, and record a passing corrected commit with the command used to open the result.

Each ticket should describe a result a builder can verify. Link published GitHub issues to their branches and PRs. Use a closing reference for completed work and a regular reference when the PR delivers part of the issue.

## Decisions to revisit with evidence

| Decision | What to learn first |
| --- | --- |
| Storage and handoff delivery | Measure how the local store handles dependency queries, restart recovery, and notice redelivery. Revisit the existing Neo4j and Redis proposals when those requirements justify separate services. |
| Runner and provider choices | Verify start, resume, cancellation, trace export, and execution-host policy for each candidate. Test real sessions before promising compatibility. [Cline adapter](https://github.com/madelineyounes/agent-sdlc/issues/8) · [Claude Code adapter](https://github.com/madelineyounes/agent-sdlc/issues/9) · [Hosted model option](https://github.com/madelineyounes/agent-sdlc/issues/22) |
| BAML and implementation language | Try BAML on one structured proposal or critique if prompt maintenance becomes a problem. The coordinator stays in Python, because [measurements](coordinator-speed.md) show other costs are larger. [BAML proposal](https://github.com/madelineyounes/agent-sdlc/issues/21) · [Language investigation](https://github.com/madelineyounes/agent-sdlc/issues/19) |
| Cloud and mobile controls | Decide which work may leave the builder's machine, which artifacts can be viewed remotely, and which actions require the builder's approval. Prove monitoring and reconnection before adding remote execution controls. |

Existing GitHub issues are planning inputs for this roadmap. Their current status still lives in GitHub.
