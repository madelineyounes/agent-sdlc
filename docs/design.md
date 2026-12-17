# Arachne runtime design draft

This draft describes how the coordinator can run work from the [product specification](spec.md). The first pilot is local. Two workers take separate Git worktrees, exchange a handoff, and bring a decision back to the builder. The board shows which work can continue while they decide. Neo4j and Redis describe one persistence and delivery option. The [delivery roadmap](roadmap.md) starts by testing the local requirements.

## Decisions and proposals

A decision card asks one question. It shows the agent's recommendation, at most two next-best options, the practical effect of each option, and which tasks are waiting. Link to the current design and evidence. Include a small diagram when the choice changes a workflow or data relationship.

> **Should workers post follow-up issues automatically?**
>
> **Recommendation** Review drafts first. One click creates the issue after you've seen its scope.
>
> **Alternative** Auto-file drafts from selected repositories. This saves a click and gives agents permission to add to those backlogs.
>
> **Waiting on this decision** Publishing the proposed issues. Active coding tasks can continue.
>
> **Actions** Keep drafts for review · Request revisions · Defer

An issue proposal shows the target repository, the problem, the smallest useful scope, how you'll know it is fixed, and possible duplicates. You can edit it, link an existing issue, approve publication, or dismiss it. A design proposal opens a versioned design with its diagram and related issues. If the proposal changes, the card requests approval again. The coordinator records the version you approved and routes the response back to the affected sessions.

## State and communication

### Local pilot storage

The coordinator stores the local pilot in a SQLite file. Projects, notes, sources, and sketches are saved there too. Notes and sketches carry a version, so an edit based on an older copy is refused. The coordinator uses that ID to scope task dependencies, decision approvals, and attempts. Keep one write path through the coordinator.

Tasks, decisions, and attempts use separate tables. An approval references the decision that names the exact revision. Adding a task and its prerequisite edges commits in one transaction. On restart, load the project by ID, recover each attempt's session ID, and recheck its runner before dispatching work. A test closes and reopens the database and checks recovery, blockers, and the tasks an approval releases. [SQLite foreign keys](https://www.sqlite.org/foreignkeys.html)

SQLite's `user_version` records the schema version. Opening a database applies the missing entries from `MIGRATIONS` in `coordinator/store.py` in one transaction, so a failed upgrade leaves the file as it was. An older coordinator refuses a database from a newer one. To change the schema, append an entry.

Handoffs use the same file. The coordinator stores the message and one delivery per recipient in a transaction, then writes each recipient's pending messages to `agent-sdlc-inboxes/<recipient>.json`. Those files are a cache. Delete them and `python -m coordinator.handoffs inbox <recipient>` writes them again. A recipient runs `start` before acting and `ack` when finished. After a restart, a message marked `started` tells the recipient to check the evidence before repeating anything. This covers local delivery without Redis.

The Neo4j proposal below represents dependencies as graph relationships and uses transactions for durable writes. SQLite covers the pilot's direct blocker and release queries with joins and needs no database service. If the coordinator later needs a shared database across hosts, or deeper graph queries become a bottleneck, benchmark the same restart and dependency fixture in Neo4j. To migrate, preserve project, task, decision, revision, and attempt IDs. Compare recovered records and query results before switching the coordinator's write path. [Neo4j transactions](https://neo4j.com/docs/operations-manual/current/database-internals/concurrent-data-access/)

### Graph and cache proposal

```mermaid
flowchart LR
    Human["You"] <-->|"Decisions, board, activity"| App["Local workstream UI"]
    App <--> Coord["Coordinator"]
    Coord <-->|"Issues and PR status"| GitHub["GitHub"]
    Coord <-->|"Sessions, evidence, approvals"| Graph["Neo4j"]
    Coord <-->|"Publish and consume handoffs"| Cache["Redis inboxes and context cache"]
    Coord <-->|"Assignments, handoffs, and progress"| Workers["Agent sessions in Git worktrees"]
```

| Component | Owns |
| --- | --- |
| Graph database | Workstreams, tasks, dependencies, GitHub links, agent identities, sessions, attempts, model choices, handoffs, decisions, execution slots, and verification records. |
| Redis | Cached context snapshots and inbox notices. Each addressed agent gets a notice. A team handoff fans out to its recipients. |
| Artifact storage | Full transcripts, designs, patches, and logs. The graph records where to find them and which revision produced them. |
| GitHub | Issue and PR content, links, and open or closed state. The app owns its own workflow columns. |

An agent identity can have many sessions. A task can have many attempts, each with a worktree, starting SHA, and resolved model route. A handoff links sender and recipients to the task and supporting artifacts. A decision links the approved design or issue draft to the tasks it releases. A verifier result links directly to the tested commit. These relationships let you answer questions such as “Which decision is blocking this issue?” or “Who used the design that just changed?” Keep one durable write path through the coordinator. Use unique IDs and transactions to claim work. [Neo4j concurrency documentation](https://neo4j.com/docs/operations-manual/current/database-internals/concurrent-data-access/)

Move a candidate into review after its configured check passes on the recorded SHA. A changed candidate needs fresh evidence and review. For a dependent task, require a starting commit that contains the reviewed prerequisite commits. An integration conflict goes into **Needs you** with the blocked task and conflict details.

### What passes from cache to cache

An agent publishes a short note, finding, question, or handoff through the coordinator. The message includes a stable ID, author, recipients, workstream, task, and links to evidence. The coordinator stores the message and a delivery record in one graph transaction, then queues a Redis notice. Recipients use the notice to refresh their cached context and record receipt by message ID. Duplicate deliveries are safe. Code or design changes create a new revision so recipients can tell when a handoff has gone stale.

An inbox can be rebuilt from durable pending messages after a restart, and context can be rebuilt from the graph and artifacts after cache eviction. The alternative of treating a shared cache as the only message store is simpler to prototype, but losing the cache could lose a decision or handoff. This draft uses application-level messages that work across model providers. Model prompt caches remain internal to the runner. [Redis Streams delivery and acknowledgment](https://redis.io/docs/latest/develop/use-cases/streaming/)

Scope inbox reads and artifact links to authorized workstreams. Agent text and imported issue content can propose actions. Scheduling, approvals, and publication require explicit application commands.

## GitHub board

Import issues from selected repositories and key them by GitHub ID. Show app status and GitHub open or closed state on the same card. Refresh issue and PR data by polling in the local pilot. Mark stale data when sync fails. Moving a board card can queue or pause work according to its prerequisites. Closing a GitHub issue is a separate, explicit action.

Only approved issue drafts can publish. Record the approved version and a stable publication ID before calling GitHub. If the request times out, reconcile against the publication ID in the issue before trying again. The first board lives in Arachne and links to GitHub. GitHub Projects can later mirror workflow columns if you want the same view in GitHub. [GitHub Issues API](https://docs.github.com/en/rest/issues/issues) · [GitHub Projects API](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects)

## Agent slots and model routing

Connect Cline, Codex, and Claude Code through the shared [coding runner adapter contract](runners.md). Choose the runner and model together for each role or repository.

The global cap is eight live executions, including the lead when it is running. Configure a lower cap and optional per-model limits for local hardware. Queue work when a limit is reached. A worker waiting on you releases its slot only after the runner confirms it has stopped executing. A lost heartbeat alone cannot free the slot. On restart, reconcile active sessions and existing worktrees before starting replacements.

The configuration below is illustrative. Enter your own provider and model IDs. The router validates that a model supports the task's required tools and context size before dispatch. Use a small model for summaries and issue drafts, and choose local or hosted models for planning, coding, or review. You can override a role for the next attempt. Each attempt records its chosen route, model, configuration revision, and any fallback reason.

```toml
[execution]
max_agents = 8

[models.local_small]
provider = "ollama"
model = "<installed-model-id>"
max_parallel = 2

[models.hosted_coding]
provider = "<hosted-provider>"
model = "<coding-model-id>"
credential_env = "SDLC_MODEL_API_KEY"

[models.local_coding]
provider = "ollama"
model = "<installed-coding-model-id>"
max_parallel = 1

[routes]
planning = ["hosted_coding"]
implementation = ["hosted_coding"]
review = ["hosted_coding"]
summary = ["local_small"]
issue_drafting = ["local_small"]

[repositories."owner/private-project"]
local_only = true

[repositories."owner/private-project".routes]
planning = ["local_coding"]
implementation = ["local_coding"]
review = ["local_coding"]
```

Repository routes override the default for that role. Ordered routes can name fallback models. Filter them against repository policies before selecting a model. If a local-only repo has no eligible route, show why it is waiting and ask for a local route. Keep credentials outside the graph and cache. Ollama is the proposed local adapter. [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)

## Runtime acceptance cases

- Recover two independent attempts after a coordinator restart. With eight active sessions, queue the ninth. A dependent task starts from a commit containing the approved prerequisite commits.
- Deliver a handoff to two agents. Rebuild lost cache state without duplicate effects. Simulate a timed-out GitHub create request and reconcile it to one issue.
- Run the same fixture through two runner adapters. Confirm that a local-only task waits when its route is unavailable. Export captures for comparison with the same independent verifier. [Pomona](https://github.com/madelineyounes/agent-eval-harness)
