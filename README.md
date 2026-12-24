# Arachne

Arachne is a design tool and code factory for personal projects and rapid prototypes.

1. **You design.** Sketch an idea, collect references, and approve a spec.
2. **Arachne builds.** It turns the spec into GitHub-linked tasks, runs coding agents on them, and checks their work.
3. **You decide.** You get back a prototype with evidence of what passed, and you can see why the code took the shape it did.

## Why "Arachne"?

In Greek myth, Arachne was a mortal weaver who boasted that she was better than Athena, the goddess of weaving, and challenged her to a contest. Her tapestry was flawless, and every thread in it told a story. But she had dared to rival a god, and for that hubris Athena turned her into a spider, doomed to weave for ever.

Handing software development to AI agents is a similar kind of hubris. It assumes one person with a few coding agents can do the work of a whole engineering team. We may well share Arachne's fate, spinning threads for ever and never quite finishing. The name is a reminder to stay humble: keep a person making the decisions, and demand evidence before trusting the weave.

Arachne also does the same kind of work its namesake did:

- **It weaves many threads into one piece.** Specs, sources, decisions, tasks, GitHub issues, agent sessions, and commits are separate strands. Arachne ties them together into one project record.
- **The weave tells the story.** Every commit links back to the task, spec criteria, decisions, and sources behind it, so you can read why the code exists, not just what it does.
- **It sits at the centre of a web.** Tasks and their prerequisites form a web, and Arachne coordinates the agents working across it, up to eight at a time.

## Quick start

You need Git and Python 3.12. The coordinator has no other dependencies.

```sh
git clone https://github.com/madelineyounes/agent-sdlc.git
cd agent-sdlc
python3.12 -m coordinator.server --port 8080
```

Open <http://127.0.0.1:8080>. Press Ctrl+C to stop the server, along with any running agent attempts.

<details>
<summary>Installing Git and Python on a Mac</summary>

Using [Homebrew](https://brew.sh):

```sh
xcode-select --install
```

```sh
brew install python@3.12
```

Skip `xcode-select --install` if Git already works. You can also install Python 3.12 from [python.org](https://www.python.org/downloads/macos/).

</details>

### Server options and environment variables

| Setting | What it does |
| --- | --- |
| `--db <file>` | Database file to use. Default: `agent-sdlc.sqlite3`. |
| `--checkouts <folder>` | Allow task runs in checkouts under this folder. Default: your home folder. |
| `AGENT_SDLC_GITHUB_TOKEN` | GitHub token. **Read** access syncs issue and PR status on private repositories. **Issues write** lets you publish issues. **Pull requests write** lets you open draft PRs. **Administration write** lets you create repositories, and **Contents write** with **Workflows** lets you add CI checks to them. |
| `OPENAI_API_KEY` and `AGENT_SDLC_LAYOUT_MODEL` | Turn on **Group notes** and **Clean up wording** in Brainstorm. These send the board's item text to OpenAI. |

## How it works

The workflow moves through five stages. Each section below covers one.

```
Plan  →  Break into tasks  →  Run agents  →  Review and verify  →  Learn
```

### 1. Plan the project

- **Projects.** Create a named project and, optionally, add a repository URL. Reopen it later from **Saved projects**. Everything is stored in the coordinator's database, so every browser on this computer sees the same projects.
- **Overview.** See a project at a glance: tasks done, what waits on you, time and spend so far, what is ready to merge, and recent activity.
- **Brainstorm.** Add sticky notes, shapes, text, arrows, pencil drawings, and Library cards to the board, and change their colors. Changes save as you go, and **Undo** goes back. **Tidy the layout** works on this computer. **Group notes** and **Clean up wording** send the item text to the OpenAI API, and need `OPENAI_API_KEY` and `AGENT_SDLC_LAYOUT_MODEL`. Each shows a preview before anything changes. **Make spec from notes** puts the chosen notes, or all of them, into the spec draft for you to reword and save. Keep a plain list under **Plain notes**, and choose **Add to the board** to make a note from each line.
- **Research.** Save references grouped by topic, with the claim or decision each one supports, whether it came from you or an AI suggestion, and which spec revision uses it. **Keep** or **Dismiss** an AI suggestion.
- **Library.** Keep reusable tools, patterns, prompts, and check commands, linked from the home page. Choose **Insert from Library** in Research or Brainstorm to add one to a project. Arachne also suggests Library entries from approved specs and passing checks, but saves one only when you choose **Save to Library**.
- **Spec.** Save a spec draft. It copies the saved sources and links each cited claim to its source. Each acceptance criterion gets a number, such as `AC-3`. A draft marks the criteria it adds or rewords. To approve a revision, enter a rationale and choose **Approve revision**.
- **UI specs.** Sketch each screen of the app as a frame, and link it to the criteria it meets. Name a flow to group its screens. Use **Earlier** and **Later** to set the step order, then drag a frame's **Move** button or press its arrow keys to arrange the canvas. Write one line per element, such as `# Pantry`, `[Add an item]`, or `- Milk | 3 days`. Save reusable layout lines as UI components in the Library and insert them in a frame. Under **Theme**, use a photo, a description, another project's theme, a starter theme, or a theme from your Library. Save a chosen theme to the Library to reuse it. Before a frame or theme is saved, Arachne lists the tasks it changes. Each save makes a new spec draft. Once you approve it, an agent's brief includes the frames, flow steps and theme for its task's criteria. Components remain editable layout lines and changes to Library items do not rewrite saved frames or themes.

> **Tip:** Keep a criterion's number when you reword it, so its tasks stay linked. If your spec was approved before criteria had numbers, save and approve it again.

<details>
<summary>Upgrading from an older version</summary>

Projects saved in the browser by an older version are copied to the coordinator when you open Arachne. The browser copy stays until you choose **Remove browser copies**.

</details>

### 2. Break the work into tasks

After the spec is approved, open the **Task board**.

- Give each task a goal, the acceptance criteria it meets, its prerequisites, and its checks. A check is a command, or just a name when a person reviews it. After saving it, open **Check kinds, criteria and gates** in the task editor to set its kind, link criteria, or make it optional.
- Choose **Approve checks** on the card. Checks can't run or count until you do.
- The board and dependency graph update together. The board also lists any criteria that no task covers.
- Add tags, then use **Filter by tag** to narrow the board. The graph highlights matches and keeps their dependencies visible.
- **Enhance** suggests existing tags and prerequisites based on a task's title. Choose **Apply to draft** or **Decline**, then **Save task**.

When you approve a later spec revision, its tasks carry forward with their status, links, and issue drafts. A task whose criteria changed is marked for review until you choose **Confirm**.

**Timeline and estimates.** The Roadmap's **Timeline** tab shows past attempts at the times they ran, and striped estimate bars for the work left. A task's bar never starts before its prerequisites finish. Estimates come from finished tasks: a range, its confidence, and how many tasks it uses. With fewer than three finished tasks, Arachne says so and gives no number. The work-left table's rows add up to its total. **Measured spend** shows only what runners reported, and counts attempts with no reported cost as unknown. In **Needs you**, an agent's question shows what the waiting work may take once answered.

**A repository with CI checks.** Tick **Also create its repository on GitHub** under **New project**, or open **Repository and CI** in a project. Choose an owner (**Find my accounts** lists your account and organizations), a name, and a visibility, which starts as private. Arachne proposes a workflow from the checks you approved on tasks, the check templates in your Library, or a starter for the stack in your approved spec, and says where each came from. Edit it, then choose **Preview** to see the repository and every file in its first commit. Nothing reaches GitHub until you approve. The workflow pins each action to a commit SHA, starts with `permissions: {}`, grants each job only what it needs, and gives each job a timeout.

- For a new repository, the workflow is in the first commit, and the repository's URL is saved on the project. **Clone it** puts a checkout inside the folder allowed for task runs.
- If the project already has a GitHub repository, the workflow goes on the branch `arachne/ci-checks` with a draft pull request. The default branch is never changed.
- If GitHub doesn't answer, **Try again** finds what was already created instead of making a second one. If the token lacks a permission, Arachne names it. Without Workflows, the repository is created and the approved workflow stays here as a draft until you try again.

**Linking to GitHub.** Open a saved task to attach an issue or pull request, and choose **Sync GitHub links** to refresh its status. To publish a new issue, save the issue draft, approve it, and choose **Publish on GitHub**. If GitHub doesn't confirm, **Check GitHub** looks for the original request, and the publication stays pending until the issue is found.

### 3. Run agents

1. Under **Run tasks**, enter the full path of a local Git checkout. It must be inside your home folder, unless you started the server with `--checkouts`.
2. Choose a runner:
   - **Scripted** makes no changes. Use it to try the flow.
   - **Claude Code** and **Codex** run as you, use your account, and edit files.
   - **Routes** lets Arachne choose the runner and model from your routes. It appears once a route is set up, or when the project keeps its work on this computer.
3. Select **Start** on a ready card, or drag it to **In progress**.

**Routes.** In **Settings → Models**, add the models your runners can use: a short name, the model ID, whether it runs hosted or on this computer through Ollama or Unsloth, whether it supports tool calling, and its context size. A local model can also name its server's address on this computer. Credentials stay with each runner, never in Arachne's database. In **Routes**, list runner and model pairs for each role, in order. Routes for every project are the default, and a project can have its own list for a role. **Keep this project's work on this computer** skips hosted routes for that project. Each attempt takes the first route that can run: allowed by the project's policy, with its runner installed and a model that has the tool calling and context the role needs. A local model also needs its server running with that model installed or loaded. **Agents** shows the model, the route, the routes revision, and every route it passed over and why. A local-only task with no route that can run waits in **Waiting** with the reason, and starts by itself once one can: Arachne checks again when you save routes and every 30 seconds. Only the Implementation role runs today. Codex and OpenCode run local models on either server. Claude Code runs hosted models only, and Cline doesn't take a route's model yet. Arachne looks for Ollama at `http://127.0.0.1:11434` and Unsloth at `http://127.0.0.1:8888`, unless a model names its own address or `AGENT_SDLC_OLLAMA_URL` or `AGENT_SDLC_UNSLOTH_URL` is set. For Unsloth, set `AGENT_SDLC_UNSLOTH_API_KEY` to its API key before you start Arachne. Only the runner process that uses it receives the key. Setup for both servers is in [local model servers](docs/runners.md#local-model-servers).

**Agent health.** **Agents → Health** shows each route that ran in this project or is set up for it: a route is a runner, a model, and whether the model runs hosted or on this computer. For each one it shows attempts, how many tasks it passed the first time (its first attempt on the task passed every required check or was approved), how often it asked you a question, the median time of a finished attempt, and the cost per verified task. A measurement Arachne doesn't have, such as the cost of an attempt whose runner did not report one, shows as **Unknown**, never as zero. Routes ran different tasks, so the page says the numbers are not a fair race, and links to a comparison for each task that ran on more than one route. A route whose runner is not installed, whose local model is missing or whose Ollama or Unsloth server is down, or that failed its last two attempts, says what is wrong and what to do next. **Pause route** saves a new routes revision that routing passes over, and records why on the next attempt. **Resume route** undoes it, and **Change the fallback order** opens the routes in Settings.

**Moving cards.** Drag a card to another column, or use **Move** on the card with the keyboard. Arachne does what the column means: **In progress** starts or resumes the work, **Waiting** pauses it, and **Done** approves its commit once every required check has passed. A move it can't make is refused with the reason, such as a task whose prerequisites aren't approved yet.

**Pausing and guiding an agent.** On a running attempt in **Agents**, choose **Pause** to stop its session and keep its worktree, and **Resume** to carry on in the same worktree. **Send guidance** pauses the agent and resumes it with your message. **Stop now** ends the attempt and keeps its worktree. The trace records these actions. Arachne offers the controls only when the runner reports a verified stop capability, and gives the reason when it cannot stop safely. The attempts table shows the worktree, model and host when recorded.

Each attempt runs in its own worktree, in a folder beside the checkout. Progress shows on the card, and history survives a reload or restart.

**Watch the work in Build.** **Live build** shows task progress, required checks, measured spend and the Timeline estimate alongside each attempt's changed files and activity. **Start preview** runs your command in the attempt's worktree apart from Arachne. Choose a checked candidate under **Preview source** to run its exact commit. A loopback preview opens in a sandboxed frame with desktop and phone sizes. Use the standalone link for apps that need same-origin storage or cannot run embedded. **Code map** reads Python and JavaScript imports and literal HTTP hosts. It marks live, paused, planned and candidate files. Pick a file to see affected work and the checks for candidates that changed it. The map can miss dependencies that are determined at runtime, so its evidence is advisory.

**Limits.** By default an attempt stops after 60 minutes, or after 15 minutes without output. Change this under **Limits for each attempt**, where you can also set automatic retries and a spend limit (Claude Code only). The card says which limit was hit, and the worktree is kept. Cost and tokens show as unknown when the runner doesn't report them.

**Comments on a decision.** Under **Needs you**, add a comment about the question, the recommendation, or one of the options, and resolve it when you're done. Comments are saved with the attempt.

**When an agent needs you.** The agent ends its turn and its question appears under **Needs you**, with a recommendation, the options, and the tasks waiting on it. Other tasks keep running. Pick an answer and give a reason, and Arachne continues in the same worktree. If it doesn't restart, choose **Continue** on the card.

**When an attempt succeeds.** Arachne commits the changes to a branch named after the task and lists the changed files. It never pushes on its own, and it stops to ask if a new file looks like a secret, such as `.env`. Choose **Push and open draft PR** to publish the branch.

### 4. Review and verify

A card moves to **In review** when an attempt leaves changes to look at, and to **Done** when you approve a verified commit. If you mark a card done yourself, that is recorded as your decision.

Verification runs from the command line. The project ID is in the workspace URL.

```sh
# List task IDs
python -m coordinator.verification --project <project-id> tasks

# Check out the exact commit, run the task's approved checks, and save the results
python -m coordinator.verification --project <project-id> run <task-id> <commit> --baseline <starting-commit> --worktree-root ../arachne-checks

# Approve the commit (refused if any check failed, is missing, or is unapproved)
python -m coordinator.verification --project <project-id> approve <task-id> <commit> --launch "python app.py"

# Check out the approved commit and print the command that opens it
python -m coordinator.verification --project <project-id> launch <task-id> --worktree-root ../arachne-prototypes
```

- `run` also lists test files changed since the starting commit, so you can spot a weakened test.
- Each check records how long it ran, shown under **Took** in **Ready to merge**.
- Use `review` to record a check that has no command.
- Check commands run without a shell, so `&&` and pipes don't work.
- To score a result in [Pomona](https://github.com/madelineyounes/agent-eval-harness), also `run` the starting commit, then use `export --baseline <starting-commit>`. Score that suite in Pomona and import its JSON report in **Ready to merge**. Arachne accepts a case only when its task ID and full commit ID match the current candidate. The metric scores and statuses are advisory and stay separate from required checks.

**Ready to merge** lists required and optional checks, their linked acceptance criteria, and earlier attempts' results for the current check definitions. Optional failures are visible and only required passing checks gate approval. **What this affects** uses the import map at the candidate commit and compares its changed and affected files with other attempts' live edits. It can miss non-import dependencies or files outside the map. The caps card shows the task's attempt count and reported token usage, with unknown values where the runner omits measurements. Running time, spend and retry limits still apply per attempt. Turn counts, review-round counts and their limits remain unavailable in the runner contract. Pomona reports are imported by the builder because scoring remains a separate tool.

**Integration branch.** `approve` merges the commit into a local branch named `arachne/integration-<start of project ID>`, then reruns approved command checks for every included task. If the merge conflicts or a required check fails, nothing changes and **Needs you** lists the affected tasks, files, and checks. Tasks that depend on approved work start from this combined commit. Approving never touches `main` or GitHub; merge the pull request yourself when ready.

### 5. Learn why the code looks the way it does

**Learn** lists every task with a commit. Open one to see the decisions behind it, the approved spec revision and criteria, the commit, and its sources. If no recorded decision explains a commit, Arachne suggests a reason and labels it as inferred. Edit it if needed, then confirm it to save it as a decision.

## The workstream view

The main screen has three panels:

- **Needs you.** Design decisions, proposed GitHub issues, and review requests. Each card leads with the question, the recommendation, and what your choice would change.
- **Issue board.** Backlog, Ready, In progress, Waiting, Review, and Done. Cards link to GitHub issues and PRs and show the assigned agent, blockers, and passing checks.
- **Agents.** Each agent's task, model, status, and latest activity. Open a session to read the evidence, send guidance, or pause work. **Health** compares routes and lets you pause one.

To explore without a project, choose **Open board demo**. Changes in the demo stay in that browser tab.

## Documentation

| Document | What it covers |
| --- | --- |
| [Product specification](docs/spec.md) | The full workflow |
| [Delivery roadmap](docs/roadmap.md) | Implementation milestones |
| [Runtime design](docs/design.md) | Decisions, persistence, agent handoffs, and model routing |
| [Runner adapters](docs/runners.md) | Cline, Codex, and Claude Code integrations |
| [Reference designs](docs/reference-designs.md) | Existing systems to evaluate |
| [Frontend mockups](docs/mockups/README.md) | Every planned screen, and how to change it |
| [Quality checks](docs/quality-checks.md) | CI checks and how to make them required on GitHub |
