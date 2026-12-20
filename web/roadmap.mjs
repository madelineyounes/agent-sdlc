import { h, webLink } from "./dom.mjs";
import { checkSummary, duration, graphColumns, numberedAttempts, shortCommit, statuses, waitingOn } from "./format.mjs";
import { emptyState, svg } from "./shell.mjs";
import { taskPanel } from "./task.mjs";

function tabs(current) {
  return h("nav", { class: "tabs", "aria-label": "Roadmap views" },
    [["roadmap", "Board"], ["dependencies", "Dependencies"]].map(([view, text]) =>
      h("a", { href: `#${view}`, "aria-current": view === current && "page" }, text)));
}

function names(tasks, ids) {
  return ids.map(id => tasks.find(task => task.id === id)?.title).filter(Boolean).join(", ");
}

function statusLine(task, { board }) {
  const { tasks, reviews } = board;
  const latest = task.attempts[0];
  const review = reviews[task.id];
  if (task.done) return h("p", { class: "small muted" }, task.done_by === "evidence" ? `Approved ${shortCommit(task.approved_commit)}` : "Marked done by you");
  if (task.state === "In progress") {
    const { number } = numberedAttempts(tasks).find(({ attempt }) => attempt.id === latest.id);
    const time = latest.status === "queued" ? "queued" : duration(latest.created_at);
    return h("p", {}, h("a", { class: "pill run", href: `#agents/${latest.id}` }, `Attempt ${number} · ${latest.runner} · ${time}`));
  }
  if (latest?.decision && !latest.decision.answer) {
    return h("p", {}, h("a", { class: "pill wait", href: `#needs/${task.id}` }, "Needs your decision"));
  }
  if (task.problem) return h("p", {}, h("a", { class: "bad", href: `#needs/${task.id}` }, "Could not combine with approved work"));
  if (task.needs_review) return h("p", { class: "bad" }, "The spec changed. Confirm this task.");
  if (task.state === "Waiting") {
    const waits = task.blockers.map(([kind, id]) => kind === "task" ? names(tasks, [id]) : id).join(", ");
    return h("p", { class: "bad" }, `Waits for ${waits}`);
  }
  if (task.state === "In review") {
    if (latest.result && latest.result.outcome !== "candidate") {
      return h("p", {}, h("a", { class: "bad", href: `#needs/${task.id}` }, "Work is not committed yet"));
    }
    if (!review) return h("p", {}, "Work finished");
    const text = review.busy ? "Checks are running" : checkSummary(review);
    return h("p", {}, h("a", { href: `#merge/${task.id}` }, `${text} · ${shortCommit(review.commit)}`));
  }
  if (["failed", "stopped", "interrupted"].includes(latest?.status)) {
    return h("p", { class: "bad" }, `Last attempt ${latest.status}. `, h("a", { href: `#agents/${latest.id}` }, "See why"));
  }
  if (latest?.result?.outcome === "no changes") return h("p", { class: "muted" }, "The last attempt changed nothing");
  return h("p", { class: "good" }, task.prerequisites.length ? "All prerequisites done" : "Ready to start");
}

export function startButton(task, { board, runner, act }, style = "button") {
  if (task.needs_review) {
    return h("button", { class: style, type: "button", "aria-label": `Confirm ${task.title} for revision ${board.spec.number}`,
      onclick: () => act("/api/tasks", { action: "confirm", id: task.id }) }, "Confirm");
  }
  if (!["Ready", "In review"].includes(task.state) || (task.state === "In review" && board.reviews[task.id])) return null;
  if (!board.checkout || !runner) {
    return h("a", { class: style, href: "#settings", "aria-label": `Set up runs for ${task.title}` }, "Set up runs");
  }
  const text = task.attempts[0]?.decision?.answer ? "Continue" : task.attempts.length ? "Start again" : "Start";
  return h("button", { class: style, type: "button", "aria-label": `${text}: ${task.title}`,
    onclick: () => act("/api/attempts", { action: "start", id: task.id, runner }) }, text);
}

function card(task, context, selected) {
  const link = kind => task.github_links.find(entry => entry.kind === kind);
  const about = [];
  for (const [kind, name] of [["issue", "Issue"], ["pull", "PR"]]) {
    const found = link(kind);
    if (found) about.push(webLink(found.url, `${name} #${found.url.split("/").at(-1)} ${found.status || "unavailable"}`), " · ");
  }
  if (task.criteria.length) about.push(task.criteria.join(", "));
  else if (about.length) about.pop();
  return h("article", { class: "card", "data-current": task.id === selected, "data-done": task.done, "aria-label": task.title },
    h("h3", {}, h("a", { class: "link", href: `#roadmap/${task.id}` }, task.title)),
    statusLine(task, context),
    about.length > 0 && h("p", { class: "small muted" }, about),
    task.tags.length > 0 && h("p", { class: "small muted" }, task.tags.join(", ")),
    startButton(task, context));
}

function filters({ board, runners, runner, local, chooseRunner, paint }) {
  const tags = [...new Set(board.tasks.flatMap(task => task.tags.map(tag => tag.toLowerCase())))].sort();
  const change = name => event => {
    local[name] = event.target.type === "checkbox" ? event.target.checked : event.target.value;
    paint();
  };
  const found = runners.filter(({ available }) => available);
  return h("div", { class: "filters", role: "search" },
    h("label", { class: "field" }, "Search tasks", h("input", { id: "task-search", type: "search", value: local.search, oninput: change("search") })),
    h("label", { class: "field" }, "Tag", h("select", { id: "task-tag", onchange: change("tag"), disabled: !tags.length },
      h("option", { value: "" }, "All tags"), tags.map(tag => h("option", { value: tag, selected: tag === local.tag }, tag)))),
    h("label", { class: "field" }, "Run with", h("select", { id: "task-runner", onchange: event => chooseRunner(event.target.value), disabled: !found.length },
      found.map(({ id, name }) => h("option", { value: id, selected: id === runner }, name)))),
    h("label", { class: "choice" }, h("input", { id: "task-waiting", type: "checkbox", checked: local.waiting, onchange: change("waiting") }), "Only waiting"));
}

function shown(task, { search = "", tag = "", waiting }) {
  const text = [task.title, task.goal, ...task.tags, ...task.criteria].join(" ").toLowerCase();
  return search.toLowerCase().split(/\s+/).every(word => text.includes(word))
    && (!tag || task.tags.some(value => value.toLowerCase() === tag))
    && (!waiting || task.state === "Waiting");
}

function noTasks(context, view) {
  const { spec, project } = context;
  if (!context.board) {
    const query = new URLSearchParams({ project: project.id });
    return emptyState("No tasks yet", spec.latest ? "Approve your spec draft to make tasks." : "Approve a spec to make tasks.",
      h("a", { class: "primary", href: `/prototype/plan.html?${query}#spec-title` }, spec.latest ? "Review the draft" : "Write the first spec"),
      project.repository && h("a", { class: "button", href: "#plan" }, "See the existing plan"));
  }
  return emptyState("No tasks yet", `Revision ${context.board.spec.number} is approved. Add the first task${context.plan ? ", or bring one in from the existing plan" : ""}.`,
    view === "roadmap" ? null : h("a", { class: "primary", href: "#roadmap/new" }, "Add task"),
    context.plan && h("a", { class: "button", href: "#plan" }, "See the existing plan"));
}

export function roadmapView(context) {
  const { board, route, local } = context;
  const selected = route[1];
  const add = board && h("a", { class: "primary", href: "#roadmap/new" }, "Add task");
  if (!board) return { title: "Roadmap", mat: true, tabs: tabs("roadmap"), body: [noTasks(context)] };
  const { tasks, criteria } = board;
  const covered = new Set(tasks.flatMap(task => task.criteria));
  const uncovered = Object.entries(criteria).filter(([key]) => !covered.has(key));
  const visible = tasks.filter(task => shown(task, local));
  const lanes = h("div", { class: "lanes", "data-scroll": "lanes" }, statuses.map(status => {
    const found = visible.filter(task => task.state === status);
    return h("section", { class: "lane", "data-status": status, "aria-label": status },
      h("h2", {}, `${status} · ${found.length}`), found.map(task => card(task, context, selected)));
  }));
  const task = tasks.find(({ id }) => id === selected);
  return {
    title: "Roadmap", mat: true, actions: [add], tabs: tabs("roadmap"),
    lead: `Scope from spec revision ${board.spec.number} · ${tasks.length} ${tasks.length === 1 ? "task" : "tasks"}`,
    body: [
      tasks.length ? [filters(context), lanes] : noTasks(context, selected === "new" && "roadmap"),
      uncovered.length > 0 && h("details", { class: "card", "data-key": "uncovered" },
        h("summary", {}, `${uncovered.length} ${uncovered.length === 1 ? "criterion has" : "criteria have"} no task`),
        h("ul", {}, uncovered.map(([key, text]) => h("li", {}, `${key}: ${text}`)))),
      (task || selected === "new") && taskPanel(context, task),
    ],
  };
}

const wide = 190, tall = 58, across = 250, down = 74;

function graph(tasks, selected) {
  const places = new Map();
  graphColumns(tasks).forEach((column, x) => column.forEach((task, y) => places.set(task.id, [x * across, y * down])));
  const width = Math.max(...[...places.values()].map(([x]) => x)) + wide;
  const height = Math.max(...[...places.values()].map(([, y]) => y)) + tall;
  const lines = tasks.flatMap(task => task.prerequisites.filter(id => places.has(id)).map(id => {
    const [fromX, fromY] = places.get(id);
    const [toX, toY] = places.get(task.id);
    const [start, end, bend] = [fromY + tall / 2, toY + tall / 2, toX - 30];
    const waiting = !tasks.find(other => other.id === id).done;
    return svg("path", { d: `M${fromX + wide} ${start}H${bend}V${end}H${toX - 3}`, fill: "none", stroke: "currentColor",
      "stroke-width": 1.5, "marker-end": "url(#arrow)", ...(waiting && { "stroke-dasharray": "6 5" }) });
  }));
  const arrow = svg("marker", { id: "arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto" },
    svg("path", { d: "M0 0L10 5L0 10Z", fill: "currentColor" }));
  return h("div", { class: "scroll", "data-scroll": "graph" },
    h("div", { class: "graph", style: `width:${width + 6}px;height:${height + 6}px;margin:4px` },
      svg("svg", { width, height, "aria-hidden": "true" }, arrow, ...lines),
      tasks.map(task => {
        const [x, y] = places.get(task.id);
        return h("a", { class: "node", href: `#dependencies/${task.id}`, "data-state": task.state, style: `left:${x}px;top:${y}px`,
          "aria-current": task.id === selected && "true" }, h("strong", {}, task.state), h("span", {}, task.title));
      })));
}

function whyPanel(task, context) {
  const { tasks } = context.board;
  const waits = tasks.filter(other => task.blockers.some(([, id]) => id === other.id));
  const blocks = waitingOn(tasks, task.id);
  const asking = waits.filter(({ attempts: [latest] }) => latest?.decision && !latest.decision.answer);
  const link = other => h("a", { href: `#dependencies/${other.id}` }, other.title);
  return h("aside", { class: "card", "aria-labelledby": "why-title" },
    h("p", { class: "muted" }, `Selected · ${task.state}`),
    h("h2", { id: "why-title" }, waits.length ? "Why it can't start" : task.title),
    waits.length > 0 && h("p", {}, h("strong", {}, task.title), " needs work that is not approved yet."),
    waits.map(other => h("p", { class: "note" }, link(other), ` · ${other.state}`)),
    asking.map(other => h("p", { class: "note pink" }, "Your decision: ",
      h("a", { href: `#needs/${other.id}` }, other.attempts[0].decision.question.question))),
    h("dl", { class: "facts" },
      h("dt", {}, "Unblocks"), h("dd", {}, blocks.length ? blocks.map(({ title }) => title).join(", ") : "No other task"),
      h("dt", {}, "Needs"), h("dd", {}, names(tasks, task.prerequisites) || "Nothing first")),
    h("a", { class: "button", href: `#roadmap/${task.id}`, "aria-label": `Open ${task.title}` }, "Open task"));
}

export function dependenciesView(context) {
  const { board, route } = context;
  const view = { title: "Roadmap", mat: true, tabs: tabs("dependencies"),
    lead: "Arrows point from a prerequisite to the task that needs it. A task starts only when its prerequisites are approved." };
  if (!board?.tasks.length) return { ...view, body: [noTasks(context)] };
  const { tasks } = board;
  const task = tasks.find(({ id }) => id === route[1]) ?? tasks.find(({ state }) => state === "Waiting") ?? tasks[0];
  return { ...view, body: [
    h("h2", {}, "Work and its prerequisites"),
    graph(tasks, task.id),
    h("div", { class: "columns" }, whyPanel(task, context),
      h("details", { class: "card", "data-key": "graph-list" }, h("summary", {}, "View as a list"),
        h("ul", {}, tasks.map(each => h("li", {}, `${each.title} (${each.state.toLowerCase()})`,
          each.prerequisites.length > 0 && ` needs ${names(tasks, each.prerequisites)}`))))),
  ] };
}
