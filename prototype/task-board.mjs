import { coordinatorRequest } from "./coordinator-api.mjs";
import { fillLibraryChoices } from "./library-choices.mjs";
import { setupLearn } from "./learn.mjs";
import { setupIssuePublication } from "./issue-publication.mjs";

const endpoint = "/api/tasks";
const statuses = ["Ready", "In progress", "Waiting", "In review", "Done"];
const active = ["queued", "running"];

function matchesTag(task, tag) {
  return !tag || task.tags.some(value => value.toLowerCase() === tag);
}

export function parseChecks(text) {
  return text.split("\n").map(line => line.trim()).filter(Boolean).map(line => {
    const [name, ...command] = line.split(": ");
    return { name, command: command.join(": ") };
  });
}

export function formatChecks(checks) {
  return checks.map(({ name, command }) => command ? `${name}: ${command}` : name).join("\n");
}

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function resultText({ outcome, branch, commit, note }) {
  if (outcome === "candidate") return `Candidate ${commit.slice(0, 12)} on branch ${branch}`;
  if (outcome === "no changes") return "The runner made no changes.";
  if (outcome === "held") return "Not committed. These files look like secrets:";
  return `Could not commit the work: ${note}`;
}

function attemptView(attempt, open) {
  const view = element("details", null, "attempt");
  view.dataset.attempt = attempt.id;
  view.open = open;
  const latest = attempt.events.at(-1)?.[1];
  const progress = latest ? `: ${latest}` : "";
  const status = attempt.status === "needs_input" ? "asked a question" : attempt.status;
  view.append(element("summary", `${attempt.runner} ${status}${progress}`));
  const facts = [
    `Version ${attempt.version || "unknown"}`,
    `Started ${new Date(attempt.created_at).toLocaleString()}`,
    attempt.finished_at && `Ended ${new Date(attempt.finished_at).toLocaleString()}`,
    `From commit ${attempt.starting_commit.slice(0, 12)}`,
    `Worktree ${attempt.worktree}`,
    attempt.session_id && `Session ${attempt.session_id}`,
    attempt.retry && `Automatic retry ${attempt.retry}`,
    attempt.finished_at && `Cost ${attempt.dollars === null ? "unknown" : `$${attempt.dollars.toFixed(attempt.dollars < 1 ? 4 : 2)}`}`,
    attempt.finished_at && `Tokens ${attempt.input_tokens ?? "unknown"} in, ${attempt.output_tokens ?? "unknown"} out`,
  ].filter(Boolean);
  if (attempt.decision?.answer) {
    const { question, answer, reason } = attempt.decision;
    facts.push(`Asked: ${question.question}`, `You answered: ${answer}`, `Reason: ${reason}`);
  }
  view.append(...facts.map(fact => element("small", fact)));
  const events = element("ol");
  events.append(...attempt.events.map(([kind, message, at]) => element("li",
    `${new Date(at).toLocaleTimeString()} ${kind}${message ? `: ${message}` : ""}`)));
  view.append(events);
  return view;
}

// Evidence comes from an agent, so only a plain web link becomes clickable.
function evidenceItem(text) {
  const item = element("li");
  const link = /^https:\/\/\S+$/.test(text) && element("a", text);
  if (link) {
    link.href = text;
    link.rel = "noreferrer";
  }
  item.append(link || text);
  return item;
}

export function waitingOn(tasks, id) {
  const found = new Set([id]);
  for (const key of found) {
    for (const task of tasks) if (task.prerequisites.includes(key)) found.add(task.id);
  }
  return tasks.filter(task => found.has(task.id) && task.id !== id && !task.done);
}

function svgElement(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function renderGraph(graph, tasks, tag) {
  if (!tasks.length) {
    graph.replaceChildren(element("p", "Add a task to see its dependencies.", "muted"));
    return;
  }
  const rows = new Map(tasks.map((task, index) => [task.id, 24 + index * 52]));
  const width = 495;
  const height = tasks.length * 52;
  const graphNode = svgElement("svg", {
    viewBox: `0 0 ${width} ${height}`, width, height, role: "img",
    "aria-labelledby": "task-graph-title task-graph-description",
  });
  const title = svgElement("title", { id: "task-graph-title" });
  title.textContent = "Task prerequisites";
  const description = svgElement("desc", { id: "task-graph-description" });
  const names = new Map(tasks.map(task => [task.id, task.title]));
  description.textContent = tasks.map(task => {
    const dependencies = task.prerequisites.map(id => names.get(id)).join(", ");
    return `${task.title}. ${task.state}.${dependencies ? ` Requires ${dependencies}.` : ""}`;
  }).join(" ");
  graphNode.append(title, description);
  const marker = svgElement("marker", {
    id: "dependency-arrow", viewBox: "0 0 10 10", refX: "9", refY: "5",
    markerWidth: "6", markerHeight: "6", orient: "auto",
  });
  marker.append(svgElement("path", { d: "M 0 0 L 10 5 L 0 10 Z", fill: "currentColor" }));
  graphNode.append(marker);
  for (const task of tasks) {
    for (const [index, key] of task.prerequisites.entries()) {
      const start = rows.get(key);
      const end = rows.get(task.id);
      const bend = Math.max(8, 62 - index * 10);
      graphNode.append(svgElement("path", {
        d: `M 100 ${start + 5} C ${bend} ${start + 5} ${bend} ${end - 5} 99 ${end - 5}`,
        class: "task-graph-edge", "marker-end": "url(#dependency-arrow)",
      }));
    }
  }
  for (const task of tasks) {
    const y = rows.get(task.id);
    const node = svgElement("rect", {
      x: 100, y: y - 17, width: 390, height: 34, rx: 7, class: "task-graph-node",
    });
    if (tag && matchesTag(task, tag)) node.classList.add("task-graph-match");
    const label = svgElement("text", { x: 112, y: y + 5, class: "task-graph-label" });
    const title = task.title.length > 33 ? `${task.title.slice(0, 32)}…` : task.title;
    label.textContent = `${title} · ${task.state}`;
    graphNode.append(node, label);
  }
  graph.replaceChildren(graphNode);
}

export function setupTaskBoard(project) {
  const section = document.querySelector("#task-workspace");
  const taskLink = document.querySelector("#project-task-link");
  const taskLocked = document.querySelector("#project-task-locked");
  const needs = document.querySelector("#task-needs");
  const board = document.querySelector("#project-task-board");
  const graph = document.querySelector("#project-task-graph");
  const editor = document.querySelector("#task-editor");
  const choices = document.querySelector("#task-prerequisites");
  const criteriaChoices = document.querySelector("#task-criteria");
  const coverage = document.querySelector("#task-coverage");
  const newTask = document.querySelector("#new-task");
  const error = document.querySelector("#task-error");
  const filter = document.querySelector("#task-tag-filter");
  const filterStatus = document.querySelector("#task-filter-status");
  const knownTags = document.querySelector("#task-known-tags");
  const editorTags = document.querySelector("#task-editor-tags");
  const addTag = document.querySelector("#add-task-tag");
  const enhance = document.querySelector("#enhance-task");
  const enhancement = document.querySelector("#task-enhancement");
  const enhancementChanges = document.querySelector("#task-enhancement-changes");
  const apply = document.querySelector("#apply-task-enhancement");
  const decline = document.querySelector("#decline-task-enhancement");
  const githubEditor = document.querySelector("#task-github-links");
  const githubStatus = document.querySelector("#task-github-status");
  const setup = document.querySelector("#attempt-setup");
  const limits = document.querySelector("#attempt-limits");
  const runnerChoice = setup.elements.runner;
  let revision;
  let shown;
  let refresh;
  let tasks = [];
  let criteria = {};
  let editing;
  let newId;
  let tags = [];
  let proposal;
  const showIssuePublication = setupIssuePublication(section, project, data => {
    render(data, false);
    const draft = tasks.find(task => task.id === editing)?.issue_draft;
    const locked = ["pending", "published"].includes(draft?.state);
    githubEditor.elements.issue.readOnly = locked;
    if (locked) githubEditor.elements.issue.value = draft.issue_url ?? "";
  });

  const showLearn = setupLearn(body => act(body));

  function clearPreview() {
    proposal = undefined;
    enhancement.hidden = true;
  }

  function renderEditorTags() {
    editorTags.replaceChildren(...tags.map(tag => {
      const item = document.createElement("li");
      const remove = element("button", `${tag} ×`, "pill");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove tag ${tag}`);
      remove.addEventListener("click", () => {
        clearPreview();
        tags = tags.filter(value => value !== tag);
        renderEditorTags();
        editor.elements.tag.focus();
      });
      item.append(remove);
      return item;
    }));
  }

  function addEditorTag() {
    const value = editor.elements.tag.value.trim();
    if (value && !tags.some(tag => tag.toLowerCase() === value.toLowerCase())) {
      clearPreview();
      tags.push(value);
      renderEditorTags();
    }
    editor.elements.tag.value = "";
  }

  function edit(task) {
    clearPreview();
    editing = task?.id;
    newId = undefined;
    editor.elements.title.value = task?.title ?? "";
    editor.elements.tag.value = "";
    tags = [...(task?.tags ?? [])];
    renderEditorTags();
    editor.elements.done.checked = task?.done ?? false;
    editor.querySelector("h3").textContent = task ? "Edit task" : "Add task";
    newTask.hidden = !task;
    githubEditor.hidden = !task;
    showIssuePublication(task, revision);
    githubStatus.textContent = "";
    for (const kind of ["issue", "pull"]) {
      githubEditor.elements[kind].value = task?.github_links.find(link => link.kind === kind)?.url ?? "";
    }
    githubEditor.elements.issue.readOnly = ["pending", "published"].includes(task?.issue_draft?.state);
    editor.elements.goal.value = task?.goal ?? "";
    editor.elements.checks.value = formatChecks(task?.checks ?? []);
    const option = (name, value, text, checked) => {
      const label = element("label", null, "task-option");
      const choice = document.createElement("input");
      choice.type = "checkbox";
      choice.name = name;
      choice.value = value;
      choice.checked = checked ?? false;
      label.append(choice, text);
      return label;
    };
    const lines = Object.entries(criteria);
    criteriaChoices.replaceChildren(...(lines.length ? lines.map(([key, line]) =>
      option("criterion", key, `${key}: ${line}`, task?.criteria.includes(key))) : [
      element("p", "Save and approve the spec again to number its criteria.", "muted"),
    ]));
    choices.replaceChildren(...tasks.filter(candidate => candidate.id !== editing).map(({ id, title }) =>
      option("prerequisite", id, title, task?.prerequisites.includes(id))));
  }

  function taskDraft() {
    if (!editing && !newId) newId = crypto.randomUUID();
    const input = new FormData(editor);
    const pendingTag = input.get("tag").trim();
    const included = tags.some(tag => tag.toLowerCase() === pendingTag.toLowerCase());
    return {
      id: editing ?? newId, create: !editing, project, revision,
      title: input.get("title"),
      tags: pendingTag && !included ? [...tags, pendingTag] : tags,
      prerequisites: input.getAll("prerequisite"),
      goal: input.get("goal"),
      criteria: input.getAll("criterion"),
      checks: parseChecks(input.get("checks")),
      done: input.has("done"),
    };
  }

  function questionForm(task, { id, decision: { question } }) {
    const form = element("form", null, "issue-card");
    form.dataset.attempt = id;
    const options = element("fieldset");
    options.append(element("legend", "Your answer"), ...question.options.map(text => {
      const label = element("label", null, "task-option");
      const choice = document.createElement("input");
      Object.assign(choice, { type: "radio", name: "answer", value: text, required: true });
      label.append(choice, text);
      return label;
    }));
    const label = element("label", "Reason");
    const reason = document.createElement("textarea");
    Object.assign(reason, { name: "reason", required: true, maxLength: 4000, rows: 2 });
    label.append(reason);
    const submit = element("button", "Save answer and continue", "primary");
    form.append(element("h4", question.question), element("p", `Recommended: ${question.recommendation}`));
    if (question.evidence.length) {
      const evidence = element("ul");
      evidence.append(...question.evidence.map(evidenceItem));
      form.append(element("p", "Evidence"), evidence);
    }
    form.append(options, label, element("small", null, "waiting-tasks"), submit);
    form.setAttribute("aria-label", `Question about ${task.title}`);
    form.addEventListener("submit", event => {
      event.preventDefault();
      act({ action: "answer", attempt: id, ...Object.fromEntries(new FormData(form)) }, "/api/attempts");
    });
    return form;
  }

  function problemCard({ title, problem }) {
    const others = tasks.filter(({ id }) => problem.tasks.includes(id)).map(task => task.title);
    const card = element("article", null, "issue-card");
    const list = element("ul");
    list.append(...problem.details.map(detail => element("li", detail)));
    const between = others.length ? others.join(", ") : "the latest approved work";
    card.append(
      element("h4", problem.kind === "conflict"
        ? `${title} conflicts with ${between}`
        : `${title} fails checks when combined with ${between}`),
      element("p", problem.kind === "conflict" ? "Files changed by both:" : "Failed checks:"),
      list,
      element("small", `Commit ${problem.commit.slice(0, 12)} was not added, and the integration branch is unchanged. Start the task again to redo it on top of the approved work.`),
    );
    return card;
  }

  // Keep the forms that are still open, so a refresh does not clear an answer.
  function renderNeeds() {
    const asking = tasks.filter(({ state, attempts: [latest] }) =>
      state === "Waiting" && latest?.decision && !latest.decision.answer);
    const open = new Map([...needs.querySelectorAll("form")].map(form => [form.dataset.attempt, form]));
    for (const task of asking) {
      const [latest] = task.attempts;
      const form = open.get(latest.id) ?? questionForm(task, latest);
      if (!open.delete(latest.id)) needs.append(form);
      const waiting = waitingOn(tasks, task.id).map(({ title }) => title);
      form.querySelector(".waiting-tasks").textContent = `Waiting: ${[task.title, ...waiting].join(", ")}`;
    }
    for (const form of open.values()) form.remove();
    for (const card of needs.querySelectorAll("article")) card.remove();
    const blocked = tasks.filter(({ done, problem, attempts: [latest] }) =>
      problem && !done && !active.includes(latest?.status)
      && (!latest?.result?.commit || latest.result.commit === problem.commit));
    needs.append(...blocked.map(problemCard));
    needs.hidden = !asking.length && !blocked.length;
  }

  function renderViews() {
    renderNeeds();
    const tag = filter.value;
    const visible = tasks.filter(task => matchesTag(task, tag));
    filterStatus.textContent = tag ? `${visible.length} of ${tasks.length} tasks` : "";
    const names = new Map(tasks.map(task => [task.id, task.title]));
    const covered = new Set(tasks.flatMap(task => task.criteria));
    const uncovered = Object.entries(criteria).filter(([key]) => !covered.has(key));
    coverage.hidden = !uncovered.length;
    coverage.querySelector("ul").replaceChildren(
      ...uncovered.map(([key, line]) => element("li", `${key}: ${line}`)));
    const opened = new Set([...board.querySelectorAll("details[open]")]
      .map(view => view.dataset.attempt));
    board.replaceChildren(...statuses.map(status => {
      const lane = element("section", null, "column");
      lane.dataset.status = status;
      const heading = element("header", null, "column-heading");
      heading.append(element("h3", status));
      lane.append(heading);
      for (const task of visible.filter(task => task.state === status)) {
        const card = element("article", null, "issue-card");
        const button = element("button", task.title, "text-button");
        button.type = "button";
        button.addEventListener("click", () => {
          edit(task);
          editor.elements.title.focus();
        });
        card.append(button);
        if (task.needs_review) {
          const note = `Created in revision ${task.created_revision}. Review it against revision ${revision}. `;
          card.append(actionLine(note, "Confirm", `Confirm ${task.title} for revision ${revision}`,
            { action: "confirm", id: task.id }));
        }
        if (task.goal) card.append(element("small", task.goal));
        for (const key of task.criteria) {
          card.append(element("small", key in criteria
            ? `Meets ${key}: ${criteria[key]}`
            : `${key} is no longer in the approved spec.`));
        }
        for (const check of task.checks) {
          card.append(element("small", check.command
            ? `Check: ${check.name} (${check.command})`
            : `Review: ${check.name}`));
        }
        if (!task.checks.length) {
          card.append(element("small", "No required check yet."));
        } else if (task.checks.some(check => !check.approved)) {
          card.append(actionLine("These checks need your approval. ", "Approve checks",
            `Approve checks for ${task.title}`,
            { action: "approve-checks", id: task.id, checks: task.checks }));
        }
        if (task.done_by === "builder") card.append(element("small", "Marked done by you."));
        for (const attempt of task.attempts) {
          card.append(attemptView(attempt, opened.has(attempt.id)));
        }
        const latest = task.attempts[0];
        const answered = latest?.decision?.answer;
        if (latest?.decision && !answered) card.append(element("small", "Waiting for your answer under Needs you."));
        if (latest?.status === "succeeded") {
          const result = latest.result;
          const key = { attempt: latest.id };
          if (result) card.append(element("small", resultText(result)));
          if (result?.files.length) {
            const files = element("ul", null, "attempt");
            files.append(...result.files.map(name => element("li", name)));
            card.append(files);
          }
          if (result?.outcome === "held") {
            card.append(actionLine("Remove them from the worktree and check again, or include them. ",
              "Include these files", `Commit the listed files for ${task.title}`,
              { action: "collect", ...key, files: result.files }, "/api/attempts"));
          }
          if (!result || ["held", "error"].includes(result.outcome)) {
            card.append(actionLine("", "Check again", `Check the work for ${task.title} again`,
              { action: "collect", ...key, files: [] }, "/api/attempts"));
          } else if (result.outcome === "candidate" && !task.done) {
            card.append(actionLine("", "Push and open draft PR",
              `Push ${result.branch} to GitHub and open a draft pull request`,
              { action: "publish", ...key, commit: result.commit }, "/api/attempts"));
          }
        }
        if (["Ready", "In review"].includes(task.state) && !task.needs_review) {
          const start = element("button", answered ? "Continue" : task.attempts.length ? "Start again" : "Start", "secondary");
          start.type = "button";
          start.setAttribute("aria-label", `${start.textContent}: ${task.title}`);
          start.disabled = !runnerChoice.value || !setup.dataset.saved;
          start.addEventListener("click", () => act(
            { action: "start", id: task.id, runner: runnerChoice.value }, "/api/attempts"));
          card.append(start);
        }
        if (task.tags.length) card.append(element("small", task.tags.join(", ")));
        for (const link of task.github_links) {
          const number = new URL(link.url).pathname.split("/").at(-1);
          const name = link.kind === "issue" ? "Issue" : "PR";
          const line = element("small");
          const anchor = element("a", `${name} #${number}`);
          anchor.href = link.url;
          const state = link.status || "unavailable";
          line.append(anchor, ` · ${state}${link.stale && link.status ? " (last known)" : ""}`);
          card.append(line);
        }
        for (const [kind, key] of task.blockers) {
          card.append(element("small", kind === "task"
            ? `Waiting for ${names.get(key) ?? key}`
            : `Waiting for approval of ${key}`));
        }
        lane.append(card);
      }
      return lane;
    }));
    renderGraph(graph, tasks, tag);
  }

  // Attempts change on their own, so reload the board while one is active.
  function scheduleRefresh() {
    clearTimeout(refresh);
    if (!tasks.some(task => active.includes(task.attempts[0]?.status))) return;
    const currentRevision = revision;
    refresh = setTimeout(async () => {
      try {
        const query = new URLSearchParams({ project, revision });
        const data = await coordinatorRequest(`${endpoint}?${query}`);
        if (revision !== currentRevision || section.inert) return;
        if (JSON.stringify(data) !== shown) render(data, false);
      } catch (failure) {
        error.textContent = failure.message;
      } finally {
        if (revision === currentRevision) scheduleRefresh();
      }
    }, 2000);
  }

  async function act(body, route = endpoint) {
    error.textContent = "";
    section.inert = true;
    const currentRevision = revision;
    try {
      const data = await coordinatorRequest(route, { project, revision, ...body });
      if (revision === currentRevision) render(data, false);
    } catch (failure) {
      error.textContent = failure.message;
      // An answer can be saved even though its work could not restart.
      if (body.action === "answer") {
        const query = new URLSearchParams({ project, revision });
        const data = await coordinatorRequest(`${endpoint}?${query}`).catch(() => null);
        if (data && revision === currentRevision) render(data, false);
      }
    } finally {
      section.inert = false;
    }
  }

  function actionLine(note, label, description, body, route = endpoint) {
    const button = element("button", label, "pill");
    button.type = "button";
    button.setAttribute("aria-label", description);
    button.addEventListener("click", () => act(body, route));
    const line = element("small", note);
    line.append(button);
    return line;
  }

  function render(data, resetEditor = true) {
    shown = JSON.stringify(data);
    tasks = data.tasks;
    if (setup.dataset.saved !== data.checkout) {
      setup.dataset.saved = data.checkout;
      setup.elements.path.value = data.checkout;
    }
    criteria = data.criteria;
    if (limits.dataset.saved !== JSON.stringify(data.limits)) {
      limits.dataset.saved = JSON.stringify(data.limits);
      for (const [name, value] of Object.entries(data.limits)) limits.elements[name].value = value;
    }
    const previousFilter = filter.value;
    const options = new Map();
    for (const task of tasks) {
      for (const tag of task.tags) {
        const key = tag.toLowerCase();
        if (!options.has(key)) options.set(key, tag);
      }
    }
    const values = [...options.values()].sort((first, second) => first.localeCompare(second));
    filter.replaceChildren(new Option("All tags", ""), ...values.map(tag => new Option(tag, tag.toLowerCase())));
    filter.value = options.has(previousFilter) ? previousFilter : "";
    filter.disabled = !values.length;
    knownTags.replaceChildren(...values.map(tag => new Option(tag)));
    renderViews();
    showLearn(data);
    if (resetEditor) edit(tasks.find(task => task.id === editing));
    scheduleRefresh();
  }

  async function loadRunners() {
    try {
      const { runners } = await coordinatorRequest("/api/runners");
      runnerChoice.replaceChildren(...runners.filter(runner => runner.available)
        .map(runner => new Option(`${runner.name} ${runner.version}`, runner.id)));
      if (revision) renderViews();
    } catch (failure) {
      error.textContent = failure.message;
    }
  }

  loadRunners();
  fillLibraryChoices(document.querySelector("#task-library-checks"), ({ kind }) => kind === "check", item => {
    clearPreview();
    // The name ends at the first colon, so a colon in the title would split it.
    const check = { name: item.title.replaceAll(": ", " - "), command: item.detail };
    editor.elements.checks.value = [editor.elements.checks.value.trim(), formatChecks([check])].filter(Boolean).join("\n");
    editor.elements.checks.focus();
  }).catch(failure => { error.textContent = failure.message; });
  limits.addEventListener("submit", event => {
    event.preventDefault();
    const values = [...new FormData(limits)].map(([name, value]) => [name, Number(value)]);
    act({ action: "limits", ...Object.fromEntries(values) }, "/api/attempts");
  });
  setup.addEventListener("submit", event => {
    event.preventDefault();
    act({ action: "checkout", path: setup.elements.path.value }, "/api/attempts");
  });

  filter.addEventListener("change", renderViews);
  githubEditor.addEventListener("submit", async event => {
    event.preventDefault();
    section.inert = true;
    githubStatus.textContent = "";
    const links = new FormData(githubEditor);
    const id = editing;
    const currentRevision = revision;
    try {
      const data = await coordinatorRequest("/api/task-github-links", {
        project, revision, id,
        issue: links.get("issue"),
        pull: links.get("pull"),
      });
      if (revision !== currentRevision) return;
      render(data, false);
      const task = tasks.find(task => task.id === id);
      githubStatus.textContent = task.github_links.some(link => link.stale)
        ? "GitHub status could not be refreshed for every link."
        : "GitHub links synced.";
    } catch (failure) {
      githubStatus.textContent = failure.message;
    } finally {
      section.inert = false;
    }
  });
  editor.addEventListener("input", clearPreview);
  enhance.addEventListener("click", async () => {
    if (!editor.reportValidity()) return;
    clearPreview();
    error.textContent = "";
    section.inert = true;
    const currentRevision = revision;
    try {
      const result = await coordinatorRequest("/api/task-enhancements", taskDraft());
      if (revision !== currentRevision) return;
      proposal = result;
      const changes = [
        ...result.tags.map(tag => element("li", `Add tag: ${tag}`)),
        ...result.prerequisites.map(([, title]) => element("li", `Require: ${title}`)),
        ...result.rejected_edges.map(edge => element("li", edge, "form-error")),
      ];
      enhancementChanges.replaceChildren(...(changes.length ? changes : [
        element("li", "No matching tags or prerequisites to suggest."),
      ]));
      apply.disabled = !result.tags.length && !result.prerequisites.length;
      enhancement.hidden = false;
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      section.inert = false;
      if (!enhancement.hidden) decline.focus();
    }
  });
  decline.addEventListener("click", () => {
    clearPreview();
    enhance.focus();
  });
  apply.addEventListener("click", () => {
    if (!proposal) return;
    const { tags: suggestedTags, prerequisites } = proposal;
    addEditorTag();
    tags.push(...suggestedTags);
    renderEditorTags();
    const suggested = new Set(prerequisites.map(([id]) => id));
    for (const choice of choices.querySelectorAll("input")) {
      if (suggested.has(choice.value)) choice.checked = true;
    }
    clearPreview();
    editor.querySelector('[type="submit"]').focus();
  });
  addTag.addEventListener("click", () => {
    addEditorTag();
    editor.elements.tag.focus();
  });
  editor.elements.tag.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      addEditorTag();
    }
  });
  newTask.addEventListener("click", () => {
    edit();
    editor.elements.title.focus();
  });
  editor.addEventListener("submit", async event => {
    event.preventDefault();
    error.textContent = "";
    clearPreview();
    const submit = editor.querySelector('[type="submit"]');
    submit.disabled = true;
    section.inert = true;
    const currentRevision = revision;
    try {
      const data = await coordinatorRequest(endpoint, taskDraft());
      if (revision === currentRevision) render(data);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      submit.disabled = false;
      section.inert = false;
    }
  });

  return async approvedRevision => {
    if (revision === approvedRevision) return;
    revision = approvedRevision;
    section.hidden = !revision;
    taskLink.hidden = !revision;
    taskLocked.hidden = Boolean(revision);
    editor.hidden = true;
    error.textContent = "";
    if (!revision) return;
    try {
      const query = new URLSearchParams({ project, revision });
      const data = await coordinatorRequest(`${endpoint}?${query}`);
      if (revision !== approvedRevision) return;
      editing = undefined;
      render(data);
      editor.hidden = false;
    } catch (failure) {
      error.textContent = failure.message;
    }
  };
}
