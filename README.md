# Arachne

Arachne is a design tool and code factory for personal projects and rapid prototypes. Sketch an idea, collect references, and approve a spec. The factory turns that spec into GitHub-linked work, coordinates coding agents, and brings back a prototype with evidence of what passed. You make the design decisions and can see why the code took its current shape.

Read the [product specification](docs/spec.md) for the full workflow and the [delivery roadmap](docs/roadmap.md) for the first implementation milestones.

## Your workstream view

- **Needs you** shows design decisions, proposed GitHub issues, and review requests. Each card leads with the question, the recommendation, and what your choice would change. Open the linked design, diff, or evidence when you need more detail.
- **Roadmap** shows Ready, In progress, Waiting, In review, and Done. Cards link to GitHub issues and PRs and show what each task waits for and which checks passed. **Dependencies** draws the same tasks as a graph.
- **Agents** lists every attempt with its task, runner, cost, and status. Open one to read what it did and open its worktree. Up to eight agents can execute at once across all workstreams.
- **Ready to merge** shows one commit with the agent's claims, test results, changed files, and limits used. Approve it or send it back from there.

The [runtime design draft](docs/design.md) covers decision handling, persistence, agent handoffs, and model routing. The [reference designs](docs/reference-designs.md) collect existing systems to evaluate.

The [frontend mockup](docs/mockups/README.md) shows every planned screen and how to change it.

The [quality checks guide](docs/quality-checks.md) lists the CI checks and explains how to make them required on GitHub.

## Run it

From the repository root, start Arachne with Python 3.12 and open `http://127.0.0.1:8080`.

```sh
python -m coordinator.server --port 8080
```

On a Mac, install Git and Python 3.12 first. This uses [Homebrew](https://brew.sh). You can also install Python 3.12 from [python.org](https://www.python.org/downloads/macos/).

```sh
xcode-select --install
brew install python@3.12
git clone https://github.com/madelineyounes/agent-sdlc.git
cd agent-sdlc
python3.12 -m coordinator.server --port 8080
```

Skip `xcode-select --install` if Git already works. The coordinator needs no other packages. To stop it, press Ctrl+C.

### Start from an existing repository

On the welcome page, enter a repository under **Attach a repository**. Arachne reads its planning documents, milestones, open issues, and open pull requests, and shows them under **Existing plan**. It looks for Markdown such as a README, a roadmap, or files in `docs`. Reading changes nothing on GitHub. A private repository needs a read token in `AGENT_SDLC_GITHUB_TOKEN`.

Tick what you want to build on. **Add to the spec draft** turns each unfinished checklist item into an acceptance criterion, or uses the issue title if it has none, and saves documents as sources. Add your own requirements, then approve the draft. **Add issues to the roadmap** then creates a task linked to each issue. An issue that says `Blocked by #N` waits for that task. Choose **Read again** to pick up later changes on GitHub.

### Start a new project

Create a named project and optionally add a repository URL. Refresh the page and reopen the project from **Your projects**. Projects, notes, sources, and sketches are saved by the coordinator in the same database as your specs, so every browser on this computer shows the same ones. Projects from an older version are copied from the browser when you open Arachne. The browser copy stays until you choose **Remove browser copies**.

Save notes and source links in **Brainstorm** before you save a spec draft. Each draft copies the saved sources. To approve a revision, enter a rationale and choose **Approve saved revision**. The coordinator saves spec revisions and approvals in `agent-sdlc.sqlite3`. Pass `--db` to use a different database file.

Keep things worth reusing in the **Library**, linked from the sidebar: tools, patterns, prompts, and check commands. Choose **Insert from Library** in Brainstorm to add one to a project. The next spec draft includes it with a link back to the original. Check templates can also be added to a task. Arachne proposes sources cited in an approved spec and checks that passed on an approved commit, and says where each came from. A proposal is saved only when you choose **Save to Library**.

Use **Sketch canvas** to add notes, boxes, ellipses, and connectors. Sketch changes save as you make them. Preview the tidy layout before applying it, and use **Undo layout** to restore the prior positions. For an optional AI layout, set `OPENAI_API_KEY` and `AGENT_SDLC_LAYOUT_MODEL` on the coordinator. Choosing **Preview AI layout** sends the canvas item text to OpenAI and uses the returned ordering to place existing items.

Add a topic to group and filter project sources. Record the claim or decision each source supports, and mark whether it came from the builder or an AI suggestion. The saved spec links each cited claim to its source.

After approval, choose **Add task** in **Roadmap**. Give each task a goal, select the acceptance criteria it meets, and list its required checks. A check has a command, or only a name when a person reviews it. Open the task and choose **Approve checks** before anything can run or count them. The board and graph update together, and the board lists criteria that no task covers.

Saving a spec numbers each acceptance criterion, such as `AC-3`. Keep the number when you reword a criterion so its tasks stay linked. The approval form for a later revision lists the tasks it will carry forward. They keep their status, links, and issue drafts. A task whose criteria changed stays marked for review until you choose **Confirm**.

If your spec was approved before criteria had numbers, save and approve it again to link them to tasks.

Add or reuse tags in the task editor, then choose **Filter by tag** to narrow the board. The graph highlights matches and keeps their dependencies visible.

Open a saved task to attach a GitHub issue or pull request. Choose **Sync GitHub links** to refresh their status on the card. The task keeps its local board status. For a private repository, start the coordinator with a read token in `AGENT_SDLC_GITHUB_TOKEN`.

To publish a new issue, give that token Issues write access to the target repository. Save the issue draft, approve the saved revision, then choose **Publish on GitHub**. If GitHub does not confirm the result, **Check GitHub** looks for the original request. The coordinator keeps that publication pending until it finds the issue.

Open a task or enter a new task title, then choose **Enhance**. The coordinator suggests existing tags and prerequisite tasks mentioned in the title. Review the preview and choose **Apply to draft** or **Decline**. Choose **Save task** to persist any applied changes.

To run a task, enter the full path of a local Git checkout in **Settings**. It must be inside your home folder. For another place, start the server with `--checkouts` and that folder. Then choose a runner in **Roadmap**, and select **Start** on a ready card. Arachne saves the attempt, creates a worktree in a folder beside the checkout, and shows progress. History survives a reload or restart. The scripted runner makes no changes, so use it to try the flow. Claude Code and Codex run as you, edit files in the worktree, and use your account. Stopping the coordinator with Ctrl+C also stops running attempts and opened prototypes.

Each attempt stops after 60 minutes, or 15 minutes without output. Change these in **Settings**, where you can also set a spend limit and automatic retries. Only Claude Code supports a spend limit. The attempt says which limit was reached, and the worktree is kept. Cost and tokens show as unknown when the runner does not report them.

When an attempt succeeds, Arachne commits its changes to a branch named after the task and lists the changed files. It never pushes by itself. If a new file's name looks like a secret, such as `.env`, it stops and asks first. Choose **Push and open draft PR** to publish the branch. That needs `AGENT_SDLC_GITHUB_TOKEN` with Pull requests write access, and your own Git login for the push.

If an agent needs a decision, it ends its turn and its question appears under **Needs you** with a recommendation, the options, and the tasks that are waiting. Other tasks can keep running. Choose an answer and give a reason. Arachne saves both, then continues in the same worktree. If work does not restart, choose **Continue** on the card.

A card moves to **In review** when its attempt leaves changes to look at, and to **Done** when you approve a verified commit. Marking it done yourself is recorded as your decision.

**Learn** lists each task that has a commit. Open one to see the decisions behind it, the approved spec revision and criteria, the commit, and the sources. If no decision explains it, Arachne suggests a reason from the task and labels it as inferred. Edit it if needed and confirm it to save it as a decision.

Review a commit in **Ready to merge**. **Run checks** checks out the exact commit, runs the task's approved checks, and saves the results. The page also lists changed test files, so you can see whether a test was weakened. Record your review of a check that has no command. **Approve and merge** stays off while a check is failed, missing, or unapproved. To send work back, choose **Request changes** and say what to fix. The next attempt starts from that commit with your note and the output of any failed check. **Open prototype** runs your command in a fresh copy of the commit.

Approved work is combined on a local branch named `arachne/integration-` plus the start of the project ID. Approving merges the exact commit there and runs the commands for every included task again on the result. If that fails or the merge conflicts, the branch and the task stay as they were, and **Needs you** lists the tasks and the files or checks. A task that depends on approved work starts from the combined commit. Approving never changes `main` or anything on GitHub. Merge the pull request there when you are ready.

The same steps work from the command line. The project ID is in the workspace URL, and `tasks` lists task IDs.

```sh
python -m coordinator.verification --project <project-id> tasks
python -m coordinator.verification --project <project-id> run <task-id> <commit> --baseline <starting-commit> --worktree-root ../arachne-checks
python -m coordinator.verification --project <project-id> approve <task-id> <commit> --launch "python app.py"
python -m coordinator.verification --project <project-id> launch <task-id> --worktree-root ../arachne-prototypes
```

Check commands run as your user without a shell, so `&&` and pipes do not work. To score the result in Pomona, also `run` the starting commit, then use `export --baseline <starting-commit>`.

The [runner adapter design](docs/runners.md) scopes the planned Cline, Codex, and Claude Code integrations.
