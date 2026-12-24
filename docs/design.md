# Arachne runtime design draft

This draft describes how the coordinator can run work from the [product specification](spec.md). The first pilot is local. Two workers take separate Git worktrees, exchange a handoff, and bring a decision back to the builder. The board shows which work can continue while they decide. The [delivery roadmap](roadmap.md) orders the work, and the [mockups](mockups/README.md) show the planned screens.

## The pilot as built

```mermaid
flowchart LR
    You["You"] <-->|"Specs, tasks, decisions"| App["Browser app"]
    App <-->|"127.0.0.1 only"| Coord["Coordinator"]
    Coord <--> Store["SQLite file"]
    Coord <-->|"Issues, pull requests"| GitHub["GitHub"]
    Coord <-->|"Brief, events, questions"| Runners["Agent runners"]
    Runners --> Trees["Git worktrees"]
    Coord -->|"Candidate and integration branches"| Repo["Your local checkout"]
    Coord -->|"Exact commit"| Checks["Approved checks"]
    Trees --> Repo
    Repo --> Checks
```

One Python process serves the app, starts the runners, and owns every write to the SQLite file. Each attempt works in its own Git worktree. [Coordinator measurements](coordinator-speed.md)

### What each part may access

| Part | Can reach | Limits |
| --- | --- | --- |
| Coordinator | The SQLite file, your chosen checkout, and GitHub when you set `AGENT_SDLC_GITHUB_TOKEN`. Choosing **Group notes** or **Clean up wording** in Brainstorm sends sketch text to OpenAI. | Accepts requests only from this computer. A checkout must be inside your home folder, or the folder given with `--checkouts`. It pushes a branch only when you choose **Push and open draft PR**, and never changes `main`. |
| Agents | Their worktree, plus the files, commands, and network access their runner's own settings allow. They run as you and use your runner account. | They get an [allowlist of environment variables](runners.md#what-a-runner-can-read-from-the-environment), so the coordinator's keys and tokens stay out. Codex runs with its `workspace-write` sandbox. Claude Code may edit files, and other tools need an allow rule in its settings. Cline runs every tool without asking and has no sandbox. |
| Checks | A separate checkout of the exact commit. They run as you. | Only commands you approved can run, without a shell, for up to 15 minutes each. They get the same basic variables as a runner and no credentials. |

A worktree keeps parallel edits apart. It is not a security boundary: an agent or check can read other files that your user account can read. Run only runners and repositories you trust. A stronger boundary is needed before work runs on a shared or cloud host.

## Decisions and proposals

A decision card asks one question. It shows the agent's recommendation, the other options, the practical effect of each option, and which tasks are waiting. Link to the current design and evidence. Include a small diagram when the choice changes a workflow or data relationship.

These rules apply to every decision:

- **No answer is preselected.** A recommendation is labeled, and the builder still has to choose.
- **A reason is required.** It is saved with the answer.
- **Open decisions hold up the spec.** A revision cannot be approved while a decision it depends on is open. The coordinator does not enforce this yet, because specs do not link to open decisions.
- **Every merge is confirmed.** Passing checks make a commit ready. The builder approves that exact commit, and a new commit needs its own checks and approval.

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

The coordinator stores the local pilot in a SQLite file. Projects, notes, sources, and sketches are saved there too. Notes and sketches carry a version, so an edit based on an older copy is refused. Each project's ID scopes its task dependencies, decision approvals, and attempts. Keep one write path through the coordinator.

Tasks, decisions, and attempts use separate tables. An approval references the decision that names the exact revision. Adding a task and its prerequisite edges commits in one transaction. On restart, load the project by ID, recover each attempt's session ID, and recheck its runner before dispatching work. A test closes and reopens the database and checks recovery, blockers, and the tasks an approval releases. [SQLite foreign keys](https://www.sqlite.org/foreignkeys.html)

SQLite's `user_version` records the schema version. Opening a database applies the missing entries from `MIGRATIONS` in `coordinator/store.py` in one transaction, so a failed upgrade leaves the file as it was. An older coordinator refuses a database from a newer one. To change the schema, append an entry.

Handoffs use the same file. The coordinator stores the message and one delivery per recipient in a transaction, then writes each recipient's pending messages to `agent-sdlc-inboxes/<recipient>.json`. Those files are a cache. Delete them and `python -m coordinator.handoffs inbox <recipient>` writes them again. A recipient runs `start` before acting and `ack` when finished. After a restart, a message marked `started` tells the recipient to check the evidence before repeating anything. Agent text and imported issue content can propose actions. Scheduling, approvals, and publication need an explicit command.

### Candidates and dependent work

A candidate can be approved after its required checks pass on the recorded commit. A dependent task waits until its prerequisites are approved, and then starts from a commit that contains them. An integration conflict goes into **Needs you** with the blocked task and the conflicting files.

### When to reconsider Neo4j and Redis

An earlier draft proposed Neo4j for the project graph and Redis for agent inboxes. The pilot uses neither. SQLite answers its dependency queries with joins, and handoffs survive a restart without a second service.

Reconsider them when one of these is true:

- Coordinators on more than one host must share the same records.
- Dependency or history queries become slow on real projects.
- Handoffs must reach agents on another host sooner than polling allows.

Before switching, run the same restart and dependency tests on both. Keep project, task, decision, revision, and attempt IDs, and compare the recovered records. Any cache must be rebuildable from the durable store, so losing it cannot lose a decision or handoff. [Neo4j transactions](https://neo4j.com/docs/operations-manual/current/database-internals/concurrent-data-access/) · [Redis Streams delivery](https://redis.io/docs/latest/develop/use-cases/streaming/)

## GitHub board

Import issues from selected repositories and key them by GitHub ID. Show app status and GitHub open or closed state on the same card. Refresh issue and PR data by polling in the local pilot. Mark stale data when sync fails. Moving a board card can queue or pause work according to its prerequisites. Closing a GitHub issue is a separate, explicit action.

Only approved issue drafts can publish. Record the approved version and a stable publication ID before calling GitHub. If the request times out, reconcile against the publication ID in the issue before trying again. The first board lives in Arachne and links to GitHub. GitHub Projects can later mirror workflow columns if you want the same view in GitHub. [GitHub Issues API](https://docs.github.com/en/rest/issues/issues) · [GitHub Projects API](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects)

## Agent slots and model routing

Connect Cline, Codex, and Claude Code through the shared [coding runner adapter contract](runners.md). Choose the runner and model together for each role or repository.

The global cap is eight live executions, including the lead when it is running. Configure a lower cap and optional per-model limits for local hardware. Queue work when a limit is reached. A worker waiting on you releases its slot only after the runner confirms it has stopped executing. A lost heartbeat alone cannot free the slot. On restart, reconcile active sessions and existing worktrees before starting replacements.

The pilot stores models and routes in Settings rather than this file, and only dispatches the implementation role. You can still choose a runner yourself when you start a task. The configuration below shows the shape of the settings. Enter your own provider and model IDs. The router validates that a model supports the task's required tools and context size before dispatch. Use a small model for summaries and issue drafts, and choose local or hosted models for planning, coding, or review. You can override a role for the next attempt. Each attempt records its chosen route, model, configuration revision, and any fallback reason.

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

[models.local_unsloth]
provider = "unsloth"
model = "<loaded-model-id>"
url = "http://127.0.0.1:8888"
credential_env = "AGENT_SDLC_UNSLOTH_API_KEY"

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
implementation = ["local_coding", "local_unsloth"]
review = ["local_coding"]
```

Repository routes override the default for that role. Ordered routes can name fallback models. Filter them against repository policies before selecting a model. If a local-only repo has no eligible route, show why it is waiting and ask for a local route. Keep credentials out of the database and handoff files. A local model runs on Ollama or Unsloth, at an http address on this computer. The Unsloth API key comes from an environment variable and reaches only the runner that uses it. See [local model servers](runners.md#local-model-servers). [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling) · [Unsloth API](https://unsloth.ai/docs/basics/api)

## Runtime acceptance cases

- Recover two independent attempts after a coordinator restart. With eight active sessions, queue the ninth. A dependent task starts from a commit containing the approved prerequisite commits.
- Deliver a handoff to two agents. Rebuild lost cache state without duplicate effects. Simulate a timed-out GitHub create request and reconcile it to one issue.
- Run the same fixture through two runner adapters. Confirm that a local-only task waits when its route is unavailable. Export captures for comparison with the same independent verifier. [Pomona](https://github.com/madelineyounes/agent-eval-harness)
