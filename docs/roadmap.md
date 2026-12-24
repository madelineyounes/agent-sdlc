# Arachne delivery roadmap

The goal is to take one personal project from a sketch to a verified prototype. The [product specification](spec.md) defines that experience. This roadmap orders the work by what each milestone must prove.

## Starting point

The app saves projects, specs, tasks, attempts, and decisions through the coordinator, and can run a task with a live agent. Welcome, Overview, Brainstorm, Research, Spec, Roadmap, Agents, Needs you, Ready to merge, Learn, Library, and Settings are built on the [v2 mockups](mockups/README.md), and most still miss parts of them. [What each screen still needs](#what-the-built-screens-still-need) An existing GitHub repository can be attached to build on what it already plans. [Pilot screens #67](https://github.com/madelineyounes/agent-sdlc/issues/67) Build shows live work and the Code map ahead of the rest of milestone 4. [Live build and Code map #70](https://github.com/madelineyounes/agent-sdlc/issues/70)

## Milestones

| Milestone | Build | Implementation issues | Exit check |
| --- | --- | --- | --- |
| 1. Save an idea and approve a spec | Add a project home with **New project** and **Open project**, a saved sketch with notes and links, an editable spec revision, and a decision record. Use a small local store to test the data model. | [Project workspace #25](https://github.com/madelineyounes/agent-sdlc/issues/25), [Brainstorm notes and sources #26](https://github.com/madelineyounes/agent-sdlc/issues/26), [Persistence #5](https://github.com/madelineyounes/agent-sdlc/issues/5), [Spec revisions and approval #27](https://github.com/madelineyounes/agent-sdlc/issues/27) | Create a project, save a sketch and source, approve a spec, restart, and retrieve the approved revision and its source. Edit the spec and see what needs review. |
| 2. Turn the spec into work | Add task drafts with acceptance criteria, tags, dependencies, Kanban, and a dependency graph. Implement approvals, **Enhance** previews for human-written tasks, GitHub issue publication, and issue-linked branches. | [Board and dependency graph #28](https://github.com/madelineyounes/agent-sdlc/issues/28), [Task tagging #20](https://github.com/madelineyounes/agent-sdlc/issues/20), [Task draft enhancements #30](https://github.com/madelineyounes/agent-sdlc/issues/30), [GitHub sync #11](https://github.com/madelineyounes/agent-sdlc/issues/11) | Show two ready tasks and one blocked task. Fix a dependency cycle before approval. Refine a draft, publish it once, and confirm the same GitHub issue reappears after a simulated timeout and retry. |
| 3. Build and verify the first prototype | Prove the adapter contract with a scripted runner, then connect Codex as the first live runner. Add isolated worktrees, capped execution, **Needs you**, and a fixed-commit verifier. Rebuild the pilot screens from the v2 mockups. Export a captured run to Pomona. | [Runner contract #6](https://github.com/madelineyounes/agent-sdlc/issues/6), [Worktree isolation #7](https://github.com/madelineyounes/agent-sdlc/issues/7), [Candidate verification #29](https://github.com/madelineyounes/agent-sdlc/issues/29), [Design docs #66](https://github.com/madelineyounes/agent-sdlc/issues/66), [Theme and logos #68](https://github.com/madelineyounes/agent-sdlc/issues/68), [Pilot screens #67](https://github.com/madelineyounes/agent-sdlc/issues/67) | Run two independent tasks. Pause one for a decision, restart, and resume it without relaunching the other. Reject a failed candidate and launch the corrected verified prototype. Check the report and commit agree. |
| 4. Improve sketching, research, and learning | Expand the canvas with connectors and AI cleanup previews. Add topic-grouped research with references and a Learn view backed by the decision log. Add the Library, Live build, Code map, and UI specs. | [Research sources #31](https://github.com/madelineyounes/agent-sdlc/issues/31), [Sketching canvas #32](https://github.com/madelineyounes/agent-sdlc/issues/32), [Learn view #16](https://github.com/madelineyounes/agent-sdlc/issues/16), [Visual design #18](https://github.com/madelineyounes/agent-sdlc/issues/18), [Arachne naming #15](https://github.com/madelineyounes/agent-sdlc/issues/15), [Library #72](https://github.com/madelineyounes/agent-sdlc/issues/72), [Live build and Code map #70](https://github.com/madelineyounes/agent-sdlc/issues/70), [UI specs #73](https://github.com/madelineyounes/agent-sdlc/issues/73) | Tidy and undo a sketch while preserving the builder's ideas. Follow a spec claim to its source and an implemented choice to the decision and commit. |
| 5. Compare runners and choose routes | Run the same task through Claude Code, the second runner. Let agents pass work to each other with recoverable handoffs. Test Omnigent or a direct adapter against the same contract. Add local and hosted model policies and record observed quality, cost, and latency. Show them in Agent health, the Timeline, and cost estimates. | [Meta-harness #24](https://github.com/madelineyounes/agent-sdlc/issues/24) ([evaluation](omnigent-runner.md)), [Routing #12](https://github.com/madelineyounes/agent-sdlc/issues/12), [Cross-runner pilot #13](https://github.com/madelineyounes/agent-sdlc/issues/13), [Claude Code adapter #9](https://github.com/madelineyounes/agent-sdlc/issues/9), [Cline adapter #8](https://github.com/madelineyounes/agent-sdlc/issues/8), [Recoverable handoffs #10](https://github.com/madelineyounes/agent-sdlc/issues/10), [Timeline and cost #69](https://github.com/madelineyounes/agent-sdlc/issues/69), [Agent health #71](https://github.com/madelineyounes/agent-sdlc/issues/71), [Unsloth provider #84](https://github.com/madelineyounes/agent-sdlc/issues/84) | Replay the captured trace from each runner in Pomona against identical checks. Show that a local-only project waits when its route is unavailable. Compare the workstream with the single-session baseline. |
| 6. Run away from the desk | Add a cloud execution host and a responsive monitoring view for local and cloud attempts. Add decision replies or session controls after their permissions and recovery behavior are proven. | [Cloud runner #23](https://github.com/madelineyounes/agent-sdlc/issues/23), [Phone access #17](https://github.com/madelineyounes/agent-sdlc/issues/17), [iPhone app #83](https://github.com/madelineyounes/agent-sdlc/issues/83) | Run one cloud task, see it alongside a local run on a phone, inspect a waiting decision, and recover cleanly from a disconnected host. |

Milestones 1 to 3 deliver the pilot. Start with one repository and a small result that can be launched locally. The second runner, richer routing, and cloud execution build on the same task, decision, and evidence records.

## Which milestone delivers each screen

"Pilot screens" are rebuilt from the mockup in milestone 3. The other screens keep their current look until their own milestone.

| Milestone | Mockup screens |
| --- | --- |
| 3 | [Sidebar](mockups/assets/Nav.js), [Roadmap board](mockups/Roadmap.dc.html), [Dependencies](mockups/RoadmapDeps.dc.html), [Agents](mockups/Agents.dc.html), [Needs you](mockups/NeedsYou.dc.html), [Evidence](mockups/NeedsYouEvidence.dc.html), [Ready to merge](mockups/Review.dc.html), [Empty, loading, and error states](mockups/States.dc.html), [Welcome](mockups/Welcome.dc.html), Appearance in [Settings](mockups/Settings.dc.html) |
| 4 | [Overview](mockups/Main.dc.html), [Brainstorm](mockups/Brainstorm.dc.html), [Research](mockups/Research.dc.html), [Spec](mockups/Spec.dc.html), [UI specs](mockups/SpecUI.dc.html), [Learn](mockups/Learn.dc.html), [Library](mockups/Library.dc.html), [Live build](mockups/Build.dc.html), [Code map](mockups/BuildCode.dc.html) |
| 5 | [Timeline](mockups/RoadmapTimeline.dc.html), [Agent health](mockups/AgentHealth.dc.html), [Spec evals](mockups/SpecEvals.dc.html), runners, routing, and budgets in [Settings](mockups/Settings.dc.html) |
| 6 | Hosts and phone in [Settings](mockups/Settings.dc.html), [phone screens](mockups/phone-companion.pdf) |

### What the built screens still need

Each issue lists what its mockup shows and the app does not. Agent health, routing, hosts, and the phone keep their own issues in the milestones above.

| Screen | Issue |
| --- | --- |
| Overview and Welcome | [#119](https://github.com/madelineyounes/agent-sdlc/issues/119) |
| Research | [#120](https://github.com/madelineyounes/agent-sdlc/issues/120) |
| Spec | [#121](https://github.com/madelineyounes/agent-sdlc/issues/121) |
| Spec evals | [#122](https://github.com/madelineyounes/agent-sdlc/issues/122) |
| Learn | [#123](https://github.com/madelineyounes/agent-sdlc/issues/123) |
| Library | [#124](https://github.com/madelineyounes/agent-sdlc/issues/124) |
| Roadmap board, Dependencies, and Timeline | [#125](https://github.com/madelineyounes/agent-sdlc/issues/125) |
| Agents, Live build, and Code map | [#126](https://github.com/madelineyounes/agent-sdlc/issues/126) |
| Needs you and Evidence | [#127](https://github.com/madelineyounes/agent-sdlc/issues/127) |
| Ready to merge | [#128](https://github.com/madelineyounes/agent-sdlc/issues/128) |
| UI specs | [#129](https://github.com/madelineyounes/agent-sdlc/issues/129) |
| Settings, sidebar, and shared states | [#130](https://github.com/madelineyounes/agent-sdlc/issues/130) |

## First implementation tickets

1. **Create and reopen a project.** Save a project ID, name, and optional repository link. Reload and verify that two projects with the same name keep separate records. [Project workspace #25](https://github.com/madelineyounes/agent-sdlc/issues/25)
2. **Approve a spec revision.** Save an editable revision with one user journey and acceptance criteria. Approve it and show the decision and source beside it. Editing the approved content creates a new revision.
3. **Show the next tasks and why they wait.** Derive a board and graph from one saved task list. Test two eligible tasks, a blocked dependency, and a cycle the builder can correct.
4. **Prove one verified attempt.** Run a scripted attempt against a fixed commit, show a failing check, and record a passing corrected commit with the command used to open the result.

Each ticket should describe a result a builder can verify. Link published GitHub issues to their branches and PRs. Use a closing reference for completed work and a regular reference when the PR delivers part of the issue.

## Decisions to revisit with evidence

| Decision | What to learn first |
| --- | --- |
| Storage and handoff delivery | The pilot uses SQLite. The runtime design lists [when to reconsider Neo4j and Redis](design.md#when-to-reconsider-neo4j-and-redis). |
| Runner and provider choices | Verify start, resume, cancellation, trace export, and execution-host policy for each candidate. Test real sessions before promising compatibility. [Cline adapter](https://github.com/madelineyounes/agent-sdlc/issues/8) · [Claude Code adapter](https://github.com/madelineyounes/agent-sdlc/issues/9) · [Hosted model option](https://github.com/madelineyounes/agent-sdlc/issues/22) |
| BAML and implementation language | Try BAML on one structured proposal or critique if prompt maintenance becomes a problem. The coordinator stays in Python, because [measurements](coordinator-speed.md) show other costs are larger. [BAML proposal](https://github.com/madelineyounes/agent-sdlc/issues/21) · [Language investigation](https://github.com/madelineyounes/agent-sdlc/issues/19) |
| Cloud and mobile controls | Decide which work may leave the builder's machine, which artifacts can be viewed remotely, and which actions require the builder's approval. Prove monitoring and reconnection before adding remote execution controls. |

## Ollama Cloud subscription decision

**No.** As of 23 December 2026, do not subscribe for the implementation role. The
local Codex and Ollama route has completed a real model turn in [#135](https://github.com/madelineyounes/agent-sdlc/pull/135).
There is no measured Cloud cost, latency or verified-task pass rate for Arachne
yet. The hosted route still needs a live verification run. A subscription would
commit spending before we know whether cloud inference improves the pilot.

### Costs and capacity

Ollama's current individual plans are based on tokens, with these monthly prices
in USD. [Pricing](https://ollama.com/pricing) · [Pricing change](https://ollama.com/blog/transparent-pricing)

| Plan | Monthly fee | Included monthly credits | Concurrent requests |
| --- | ---: | ---: | ---: |
| Pay as you go | $0 | Purchase as needed | 3 |
| Pro | $20 | $60 | 3 |
| Max | $100 | $300 | 10 |

Included credits expire at each monthly reset. Further requests draw from
purchased credits. Requests over the concurrency limit queue, then fail if the
queue fills. Arachne allows eight execution slots, so one Cloud implementation
route should initially use no more than three concurrent requests. Max's ten
requests would add capacity, but only after contention is measured. Pro also
offers an annual plan at $200, which is unnecessary for a trial.

### Candidate route and cost estimate

DeepSeek V4.1 Flash is an example for the implementation role because the model
advertises tool calling and a one-million-token context. Its peak rates are
$0.30 per million input tokens and $1.20 per million output tokens, with a lower
cached-input rate. [Model and rates](https://ollama.com/library/deepseek-v4.1-flash)

Assume each attempted task consumes 200,000 uncached input tokens and 20,000
output tokens across its turns. The peak cost is
`(0.2 × $0.30) + (0.02 × $1.20) = $0.084` per attempt. This is a scenario,
with no measured Arachne Cloud token totals or allowance for retries.

| Attempts per month | Pay as you go | Pro |
| ---: | ---: | ---: |
| 100 | $8.40 | $20 |
| 250 | $21.00 | $20 |
| 500 | $42.00 | $20 |
| 800 | $67.20 | $27.20 |

At these rates, the monthly Pro fee breaks even at about 239 attempts, assuming
the same model and peak uncached rates. The local route has no provider token charge
but still consumes hardware and electricity. The comparison must use cost per
independently verified task, including failed attempts, before choosing a plan.

### Data policy and integration

Cloud inference sends task briefs, code and tool results to a service outside
the builder's machine. Ollama says it processes requests transiently, does
not retain prompt or response content beyond serving the request, and does not
train on them. It retains account and usage metadata. Its current pricing FAQ
describes US hosting with possible European overflow.
[Privacy policy](https://ollama.com/privacy) · [Pricing FAQ](https://ollama.com/pricing)

Keep local-only repositories on local Ollama or Unsloth. A cloud model accessed
through a loopback Ollama server is still hosted. Arachne already excludes
remote-backed Ollama model entries from local routes. To try Cloud, add an
explicit hosted provider route and keep its credentials in the runner's
environment. Ollama documents Codex integration and an authenticated Responses
API with a subset of OpenAI capabilities, but Arachne has not verified that
integration, tool replay, resume or cancellation. The Cloud documentation also
excludes structured outputs, so do not assume support for structured proposals.
[Codex integration](https://docs.ollama.com/integrations/codex) ·
[OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility) ·
[Cloud capabilities](https://docs.ollama.com/cloud)

Revisit the decision once a builder approves a small pay-as-you-go trial on a
disposable, hosted-eligible repository. Run identical independently verified
tasks on the local route and the hosted implementation route. Record model
version, pass rate, latency, token and billed cost, including retries. Check
the provider's balance before and after the trial, because Codex's Arachne
adapter does not enforce a dollar limit. Verify that a local-only task still
waits instead of using Cloud. Consider Pro only if measured monthly spend would
justify the fee and the hosted route provides useful quality or speed gains.
Consider Max only if the three-request limit becomes a measured problem.

No account, subscription, credits or paid model request was needed to reach this
decision. This completes the paper assessment in [#22](https://github.com/madelineyounes/agent-sdlc/issues/22).

Follow the [roadmap tracker](https://github.com/madelineyounes/agent-sdlc/issues/33) for current issue status. The [dependency manifest](../.github/roadmap-dependencies.json) records each issue's direct blockers. GitHub Actions verifies those links when the manifest changes. Maintainers can also run **Sync roadmap dependencies** from Actions.
