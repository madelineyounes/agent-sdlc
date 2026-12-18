# Arachne product specification

This draft sets the product direction. The [mockups](mockups/README.md) show each screen, and the [delivery roadmap](roadmap.md) sets the order.

## The problem

A solo builder can sketch an idea or ask an agent to code it in minutes. The work slows down when they have to turn that sketch into clear decisions, split the build into tasks, coordinate multiple sessions, and work out whether the result actually works. The context ends up scattered across a whiteboard, chat transcripts, GitHub, and CI. Returning to the project later means reconstructing both what happened and why.

Arachne is a design tool and code factory for personal projects and rapid prototypes. A builder keeps the idea, references, design, tasks, agent work, and verification in one workspace. They decide what to build and approve changes in direction. The factory turns an approved design into GitHub-linked work, runs eligible tasks, and brings back a prototype with evidence tied to the code that was tested.

## From idea to prototype

```mermaid
flowchart TD
    Home["New or existing project"] --> Canvas["Brainstorm and research"]
    Home --> Resume["Resume a saved project"]
    Resume --> Roadmap["Roadmap and dependency graph"]
    Canvas --> Spec["Versioned spec and diagrams"]
    Spec --> Approve["Approve a build plan"]
    Approve --> Roadmap
    Roadmap --> GitHub["GitHub issues and linked branches"]
    GitHub --> Sessions["Agent sessions and worktrees"]
    Sessions --> Verify["CI checks and Pomona evidence"]
    Verify --> Review["Review the candidate and open the prototype"]
    Sessions --> Decision["Needs you"]
    Decision --> Sessions
    Spec --> Learn["Learn and decision history"]
    Review --> Learn
```

| Workspace | Required behavior |
| --- | --- |
| Home | Create a project for a new idea, attach an existing repository, or reopen saved work. Show the current milestone, latest candidate, and decisions waiting for the builder. Opening a project preserves the last saved state. |
| Brainstorm | Give the builder a simple sketching canvas with notes, shapes, and connectors. On request, AI can propose tidying the layout, grouping notes, or cleaning up the wording of existing notes. Show a preview and support undo. The builder supplies the ideas. |
| Research | Collect similar projects, possible approaches, and supporting sources in topic groups. A reference records its URL or repository location, the claim it supports, and where it was used. Keep user notes and AI research suggestions distinguishable. |
| Design | Turn selected notes into an editable spec revision with a problem statement, user flow, acceptance criteria, formal diagrams, open decisions, and supporting documents. The builder can approve a revision or request edits. A new revision shows which planned or active tasks it affects before changes are applied. |
| Roadmap | Show the same tasks in Kanban and dependency views. Each task carries its goal, acceptance criteria, tags, prerequisites, and linked GitHub issue when published. The graph shows exactly what is blocking a task. **Enhance** previews proposed edits to a human-written task, including tags, dependencies, checks, or a split into smaller tasks. Apply changes when the builder accepts them. |
| Agents | Show each attempt's task, runner, model, execution host, worktree or workspace, status, and trace. Open the session to inspect events and artifacts, send guidance, or request a pause. Display controls supported by that runner. |
| Needs you | Highlight requests that require a person. Each decision shows the question, evidence, recommendation, alternatives if relevant, and the tasks that are waiting. No answer is preselected, and a reason is required. Record both, then resume the affected work. Independent tasks can continue. |
| Learn | Explain a concept or design choice in the context of this project. Link the explanation to decisions, spec revisions, files or commits, and research sources. Identify inferred rationale when the decision record contains no explanation. |

### Later views

These views extend the workspaces above. They use the same records and show missing data as unknown.

| View | Required behavior |
| --- | --- |
| Timeline, in Roadmap | Show actual dates for past work and mark later bars as estimates. Never place a task before its prerequisites are approved. |
| Cost estimates, in Roadmap and Needs you | Show a range, its confidence, and how many past attempts it uses. With too little history, say so and give no number. Keep measured spend separate. Show how each answer to a decision would change time or cost when that is known. |
| Live build, in Agents | Show the changed files, current diff, and activity of each running attempt. Run the preview apart from the coordinator, and label it unchecked until its required checks pass. |
| Code map, in Agents | Show which files use which, and mark files being edited, new, or planned. Warn when two attempts change the same file. Pick a file to see which files use it directly, which are reached through those, and which task or decision it came from. Warn when a running attempt relies on it. Offer the same information as a list. |
| What this affects, in Ready to merge | For the candidate commit, show the changed source files, the files that use them directly, and the files reached through those. List other running attempts and whether their files overlap. Read this from the imports in that commit, starting with one language, and show an unsupported language as unknown. Imports can miss links through an API, database, or settings. Say so, and never use this view to approve or block a commit. |
| Agent health, in Agents | For each combination of runner, model, and host, show attempts, first-time passes, median time, cost per verified task, and how often it asked a question. Warn that routes ran different tasks, and link to comparisons of the same task. Pausing a route or changing its fallback is the builder's choice. |
| Library, across projects | Keep tools, patterns, prompts, and check commands for reuse. Arachne can propose an item and must say where it came from. Save it only when the builder agrees. |
| UI specs, in Design | Link each frame to acceptance criteria and version it with the spec revision. Show which tasks an edit affects before it applies. Offer themes from an earlier project, a library, a photo, or a description, and let the builder choose. Give an attempt the frames for its criteria. |

## How the factory runs

### Plan, verify, and publish

- An approved spec revision supplies the scope for a build. Each task points to one or more acceptance criteria and names the check or review that will prove them. Templates can propose task and check definitions. The builder confirms what gates the build. A revision cannot be approved while a decision it depends on is open.
- The coordinator uses deterministic code for dependency validation, task eligibility, GitHub synchronization, policy checks, retry deduplication, and verification gates. Use models for work that requires interpretation, drafting, design judgment, or code generation.
- GitHub owns issue and PR state. Arachne owns the local plan, scheduling state, and decisions. Approve a proposed issue before publishing it. Create or attach an issue-linked branch for published work. Use a closing link when the PR completes the issue and a reference for partial work. Show stale sync state and reconcile a timed-out publication before retrying.
- Run each attempt from a recorded starting commit in its own worktree or cloud workspace. Parallel workers may take independent tasks. A dependent task waits until its prerequisites are approved and their changes are in its starting commit. An integration conflict becomes a visible blocker.
- Run the agreed checks against the candidate commit. Use tests, builds, or scripted user journeys for behavior that can be checked directly. Use Pomona to evaluate captured agent behavior where the relevant evidence exists. Keep agent claims, test results, and evaluation scores visible as separate evidence. A failing or missing required check prevents approval. A new candidate commit needs its own verification. The builder confirms every merge.
- The first pilot ends when the builder can open or launch the verified prototype and inspect the matching diff, logs, and acceptance results. GitHub Actions or deployment can become a gate when the project requires it. [Repository quality checks](quality-checks.md) · [Pomona](https://github.com/madelineyounes/agent-eval-harness)

### Route, pause, and recover

- Keep runners behind the shared adapter contract. A route names the runner, model, execution host, and policy that allowed the selection. A local runner and a local model are separate choices. A local-only project waits if no eligible route is available. [Runner adapter contract](runners.md)
- Start with explicit routes and optional fallbacks. As comparable runs accumulate, prefer the lowest estimated cost among routes that meet the task's capability, quality, and latency needs. Record the choice, fallback reason, and observed cost or usage when available. Preserve missing measurements as unknown.
- An agent stops work on an affected task when requirements conflict, evidence is insufficient, the next action exceeds the approved scope or budget, or the requested route is unavailable. It records what it tried, the question, and the artifact or commit where work paused. The coordinator retains the task's state and records the builder's decision before work resumes.
- Preserve task, attempt, approval, decision, and verification records across restart. Agents exchange addressed handoffs through the coordinator. A cache can relay notices and provide current context. Each handoff points to durable evidence and can be redelivered without repeating the requested action.
- Cloud execution and phone monitoring use the same task and attempt records. The phone view shows activity, offline hosts, waiting decisions, and results for both local and cloud sessions. Start with a responsive view. Add remote controls after the relevant runner and approval behavior have been verified.

### Keep the evidence connected

The coordinator owns the project record. A spec revision links to sources and decisions. A task links to the spec, acceptance criteria, prerequisites, and its GitHub issue. An attempt records its runner, route, starting commit, and trace. A candidate links to an exact commit, its check results, any Pomona report, and the prototype launch instructions. Keep full transcripts and build outputs as artifacts identified by their producing revision or attempt.

The pilot keeps those records in one local SQLite file. The [runtime design](design.md) describes it, what agents and checks may access, and when to reconsider other storage. Omnigent is a candidate runner adapter. Evaluate its session history, trace fidelity, workspace controls, and failure recovery before relying on it. [Omnigent programmatic API](https://omnigent.ai/docs/programmatic)

## First pilot acceptance

Use one personal project with a small launchable result.

1. Start from a sketch and a saved reference. Approve a spec revision, reopen the project, and recover the same plan, sources, and decisions.
2. Publish an approved issue once. Show two tasks that can run together and a third that waits for a named prerequisite.
3. Run two attempts in separate worktrees. Make one request a decision and confirm that the other continues. Restart the coordinator and recover the attempts without launching duplicates.
4. Use a deliberate failure to show the check can block a candidate. Verify the corrected commit, attach its evidence, and open the prototype. Use the Learn view or decision record to explain one implemented choice with a source.

Record time from approved spec to verified prototype, time blocked on decisions, required checks passed, and agent cost where measured. Compare the same task against a single-session run using the same acceptance checks before drawing conclusions about speed or cost.
