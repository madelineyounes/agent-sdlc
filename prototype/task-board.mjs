import { coordinatorRequest } from "./coordinator-api.mjs";
import { setupIssuePublication } from "./issue-publication.mjs";

const endpoint = "/api/tasks";
const statuses = ["Ready", "Waiting", "Done"];

function taskStatus(task) {
  if (task.done) return "Done";
  return task.blockers.length ? "Waiting" : "Ready";
}

function matchesTag(task, tag) {
  return !tag || task.tags.some(value => value.toLowerCase() === tag);
}

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (className) item.className = className;
  return item;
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
    return `${task.title}. ${taskStatus(task)}.${dependencies ? ` Requires ${dependencies}.` : ""}`;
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
    label.textContent = `${title} · ${taskStatus(task)}`;
    graphNode.append(node, label);
  }
  graph.replaceChildren(graphNode);
}

export function setupTaskBoard(project) {
  const section = document.querySelector("#task-workspace");
  const taskLink = document.querySelector("#project-task-link");
  const taskLocked = document.querySelector("#project-task-locked");
  const board = document.querySelector("#project-task-board");
  const graph = document.querySelector("#project-task-graph");
  const editor = document.querySelector("#task-editor");
  const choices = document.querySelector("#task-prerequisites");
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
  let revision;
  let tasks = [];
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
    const options = tasks.filter(candidate => candidate.id !== editing).map(candidate => {
      const label = element("label", null, "task-option");
      const choice = document.createElement("input");
      choice.type = "checkbox";
      choice.name = "prerequisite";
      choice.value = candidate.id;
      choice.checked = task?.prerequisites.includes(candidate.id) ?? false;
      label.append(choice, candidate.title);
      return label;
    });
    choices.replaceChildren(...options);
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
      done: input.has("done"),
    };
  }

  function renderViews() {
    const tag = filter.value;
    const visible = tasks.filter(task => matchesTag(task, tag));
    filterStatus.textContent = tag ? `${visible.length} of ${tasks.length} tasks` : "";
    const names = new Map(tasks.map(task => [task.id, task.title]));
    board.replaceChildren(...statuses.map(status => {
      const lane = element("section", null, "column");
      lane.dataset.status = status;
      const heading = element("header", null, "column-heading");
      heading.append(element("h3", status));
      lane.append(heading);
      for (const task of visible.filter(task => taskStatus(task) === status)) {
        const card = element("article", null, "issue-card");
        const button = element("button", task.title, "text-button");
        button.type = "button";
        button.addEventListener("click", () => {
          edit(task);
          editor.elements.title.focus();
        });
        card.append(button);
        if (task.needs_review) {
          const confirm = element("button", "Confirm", "pill");
          confirm.type = "button";
          confirm.setAttribute("aria-label", `Confirm ${task.title} for revision ${revision}`);
          confirm.addEventListener("click", () => confirmTask(task.id));
          const note = `Created in revision ${task.created_revision}. Review it against revision ${revision}. `;
          const line = element("small", note);
          line.append(confirm);
          card.append(line);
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

  async function confirmTask(id) {
    error.textContent = "";
    section.inert = true;
    const currentRevision = revision;
    try {
      const data = await coordinatorRequest(endpoint, { action: "confirm", project, revision, id });
      if (revision === currentRevision) render(data, false);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      section.inert = false;
    }
  }

  function render(data, resetEditor = true) {
    tasks = data.tasks;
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
    if (resetEditor) edit(tasks.find(task => task.id === editing));
  }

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
