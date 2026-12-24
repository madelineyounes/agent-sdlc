import { h, webLink } from "./dom.mjs";
import { checkSummary, duration, graphColumns, mergeable, money, numberedAttempts, shortCommit, statuses, waitingOn } from "./format.mjs";
import { emptyState, svg } from "./shell.mjs";
import { taskPanel } from "./task.mjs";
import { breakdown, estimate, history, minutesText, schedule, ticks } from "./timeline.mjs";

function tabs(current) {
  return h("nav", { class: "tabs", "aria-label": "Roadmap views" },
    [["roadmap", "Board"], ["timeline", "Timeline"], ["dependencies", "Dependencies"]].map(([view, text]) =>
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
    const model = latest.model ? ` · ${latest.model}` : "";
    return h("p", {}, h("a", { class: "pill run", href: `#agents/${latest.id}` }, `Attempt ${number} · ${latest.runner}${model} · ${time}`));
  }
  if (latest?.decision && !latest.decision.answer) {
    return h("p", {}, h("a", { class: "pill wait", href: `#needs/${task.id}` }, "Needs your decision"));
  }
  if (latest?.status === "paused") return h("p", {}, h("a", { class: "pill wait", href: `#agents/${latest.id}` }, "Paused by you"));
  if (task.problem) return h("p", {}, h("a", { class: "bad", href: `#needs/${task.id}` }, "Could not combine with approved work"));
  if (task.needs_review) return h("p", { class: "bad" }, "The spec changed. Confirm this task.");
  if (task.state === "Waiting" && task.route_wait && !task.blockers.length) {
    return h("div", {}, h("p", { class: "bad" }, "Waiting for a local route. ", h("a", { href: "#settings" }, "Add one")),
      h("p", { class: "small muted" }, task.route_wait));
  }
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
  const drag = event => {
    event.dataTransfer.setData("text/plain", task.id);
    event.dataTransfer.effectAllowed = "move";
  };
  return h("article", { class: "card", "data-current": task.id === selected, "data-done": task.done, "aria-label": task.title,
    draggable: String(!task.done), ondragstart: drag },
    h("h3", {}, h("a", { class: "link", href: `#roadmap/${task.id}` }, task.title)),
    statusLine(task, context),
    task.milestone && h("p", { class: "small muted" }, task.milestone),
    about.length > 0 && h("p", { class: "small muted" }, about),
    task.tags.length > 0 && h("p", { class: "small muted" }, task.tags.join(", ")),
    startButton(task, context),
    !task.done && moveForm(task, context));
}

// Ask the coordinator to move a card. It does what the column means, or says why not.
export function moveTask(context, id, to) {
  return context.act("/api/attempts", { action: "move", id, to, runner: context.runner });
}

// The keyboard alternative to dragging a card.
function moveForm(task, context) {
  const submit = event => {
    event.preventDefault();
    moveTask(context, task.id, event.target.elements.to.value);
  };
  return h("form", { class: "move", onsubmit: submit },
    h("select", { name: "to", "aria-label": `Move ${task.title} to` },
      statuses.filter(status => status !== task.state).map(status => h("option", { value: status }, status))),
    h("button", { class: "button", type: "submit", "aria-label": `Move ${task.title}` }, "Move"));
}

function lane(status, found, context, selected) {
  const over = event => {
    if (!event.dataTransfer.types.includes("text/plain")) return;
    event.preventDefault();
    event.currentTarget.dataset.over = "true";
  };
  const leave = event => { delete event.currentTarget.dataset.over; };
  const drop = event => {
    event.preventDefault();
    delete event.currentTarget.dataset.over;
    const id = event.dataTransfer.getData("text/plain");
    if (id) moveTask(context, id, status);
  };
  const shortened = status === "Done" && found.length > 6;
  const visible = shortened && !context.local.showDone
    ? found.filter((task, index) => index < 6 || task.id === selected) : found;
  return h("section", { class: "lane", "data-status": status, "aria-label": status, ondragover: over, ondragleave: leave, ondrop: drop },
    h("h2", {}, `${status} · ${found.length}`), visible.map(task => card(task, context, selected)),
    shortened && h("button", { class: "button", type: "button", onclick: () => {
      context.local.showDone = !context.local.showDone;
      context.paint();
    } }, context.local.showDone ? "Show fewer" : `Show ${found.length - visible.length} more`));
}

function filters({ board, runners, runner, local, chooseRunner, paint }) {
  const tags = [...new Set(board.tasks.flatMap(task => task.tags.map(tag => tag.toLowerCase())))].sort();
  const milestones = [...new Set(board.tasks.map(task => task.milestone).filter(Boolean))].sort();
  const usedRunners = [...new Set(board.tasks.flatMap(task => task.attempts.map(attempt => attempt.runner)).filter(Boolean))].sort();
  const change = name => event => {
    local[name] = event.target.type === "checkbox" ? event.target.checked : event.target.value;
    paint();
  };
  const found = runners.filter(({ available, requires_route }) => available && !requires_route);
  const routed = board.routing?.routes || board.routing?.local_only || runner === "route"
    || runners.some(({ available, requires_route }) => available && requires_route);
  return h("div", { class: "filters", role: "search" },
    h("label", { class: "field" }, "Search tasks", h("input", { id: "task-search", type: "search", value: local.search, oninput: change("search") })),
    h("label", { class: "field" }, "Tag", h("select", { id: "task-tag", onchange: change("tag"), disabled: !tags.length },
      h("option", { value: "" }, "All tags"), tags.map(tag => h("option", { value: tag, selected: tag === local.tag }, tag)))),
    h("label", { class: "field" }, "Milestone", h("select", { onchange: change("milestone") },
      h("option", { value: "" }, "All milestones"), milestones.map(name => h("option", { value: name, selected: name === local.milestone }, name)))),
    h("label", { class: "field" }, "Runner", h("select", { onchange: change("runnerFilter") },
      h("option", { value: "" }, "All runners"), usedRunners.map(name => h("option", { value: name, selected: name === local.runnerFilter }, name)))),
    h("label", { class: "field" }, "Run with", h("select", { id: "task-runner", onchange: event => chooseRunner(event.target.value), disabled: !found.length && !routed },
      routed && h("option", { value: "route", selected: runner === "route" }, "Routes"),
      found.map(({ id, name }) => h("option", { value: id, selected: id === runner }, name)))),
    h("label", { class: "choice" }, h("input", { id: "task-waiting", type: "checkbox", checked: local.waiting, onchange: change("waiting") }), "Only waiting"));
}

function shown(task, { search = "", tag = "", waiting, milestone, runnerFilter }) {
  const text = [task.title, task.goal, ...task.tags, ...task.criteria].join(" ").toLowerCase();
  return search.toLowerCase().split(/\s+/).every(word => text.includes(word))
    && (!tag || task.tags.some(value => value.toLowerCase() === tag))
    && (!milestone || task.milestone === milestone)
    && (!runnerFilter || task.attempts.some(attempt => attempt.runner === runnerFilter))
    && (!waiting || task.state === "Waiting");
}

function noTasks(context, view) {
  const { spec, project } = context;
  if (!context.board) {
    return emptyState("No tasks yet", spec.latest ? "Approve your spec draft to make tasks." : "Approve a spec to make tasks.",
      h("a", { class: "primary", href: "#specs" }, spec.latest ? "Review the draft" : "Write the first spec"),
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
    return lane(status, visible.filter(task => task.state === status), context, selected);
  }));
  const task = tasks.find(({ id }) => id === selected);
  return {
    title: "Roadmap", mat: true, actions: [add], tabs: tabs("roadmap"),
    lead: `Scope from spec revision ${board.spec.number} · ${tasks.length} ${tasks.length === 1 ? "task" : "tasks"}`,
    body: [
      h("p", { class: "small muted" }, board.github_synced_at ? `GitHub synced ${new Date(board.github_synced_at).toLocaleString()}` : "GitHub has not been synced",
        ` · ${tasks.filter(task => task.issue_draft?.state === "draft").length} issues awaiting approval`),
      tasks.length ? [filters(context), lanes,
        h("p", { class: "small muted" }, h("strong", {}, "Keyboard: "), "drag a card to another column, or use Move on the card. A task can't move to In progress until its prerequisites are approved.")]
        : noTasks(context, selected === "new" && "roadmap"),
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
  const unaffected = tasks.filter(other => other.id !== task.id && other.state === "In progress" && !blocks.includes(other));
  const review = context.board.reviews[task.id];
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
    review && mergeable(review) && h("p", {}, h("a", { href: `#merge/${task.id}` }, `Ready to merge · ${shortCommit(review.commit)}`)),
    h("p", {}, "Running independently of this task: ", unaffected.length ? unaffected.map(other => other.title).join(", ") : "None"),
    h("a", { class: "button", href: `#roadmap/${task.id}`, "aria-label": `Open ${task.title}` }, "Open task"));
}

export function dependenciesView(context) {
  const { board, route } = context;
  const add = board && h("a", { class: "primary", href: "#roadmap/new" }, "Add task");
  const view = { title: "Roadmap", mat: true, tabs: tabs("dependencies"), actions: [add],
    lead: "Arrows point from a prerequisite to the task that needs it. A task starts only when its prerequisites are approved." };
  if (!board?.tasks.length) return { ...view, body: [noTasks(context)] };
  const { tasks } = board;
  const task = tasks.find(({ id }) => id === route[1]) ?? tasks.find(({ state }) => state === "Waiting") ?? tasks[0];
  return { ...view, body: [
    h("h2", {}, "Open work and its prerequisites"),
    h("p", { class: "small muted" }, "Dashed arrow: prerequisite pending · Solid arrow: prerequisite approved"),
    graph(tasks, task.id),
    h("div", { class: "columns" }, whyPanel(task, context),
      h("details", { class: "card", "data-key": "graph-list" }, h("summary", {}, "View as a list"),
        h("ul", {}, tasks.map(each => h("li", {}, `${each.title} (${each.state.toLowerCase()})`,
          each.prerequisites.length > 0 && ` needs ${names(tasks, each.prerequisites)}`))))),
  ] };
}

const when = (at, step) => new Date(at).toLocaleString(undefined, step < 86_400_000
  ? { hour: "numeric", minute: "2-digit" } : { weekday: "short", day: "numeric", month: "short" });
const exact = at => new Date(at).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function rangeText(range, format) {
  if (!range.enough) return null;
  return `${format(range.low)} to ${format(range.high)}, usually ${format(range.mid)}`;
}

function estimateLine(label, range, format, unit) {
  return [h("dt", {}, label), h("dd", {}, range.enough
    ? [rangeText(range, format), h("br"), h("span", { class: "small muted" },
      `${range.confidence[0].toUpperCase()}${range.confidence.slice(1)} confidence · from ${range.count} finished ${range.count === 1 ? "task" : "tasks"}`)]
    : `Not enough history: ${range.count} finished ${range.count === 1 ? "task" : "tasks"}${unit}. Arachne gives a number after 3.`)];
}

function bar(from, to, { start, end }, style, label) {
  const span = to - from;
  const left = ((start - from) / span) * 100;
  const width = Math.max(((end - start) / span) * 100, 0.6);
  return h("span", { class: `tl-bar ${style}`, style: `left:${left}%;width:${Math.min(width, 100 - left)}%`, title: label },
    h("span", { class: "visually-hidden" }, label));
}

const running = status => ["queued", "running"].includes(status);

export function timelineView(context) {
  const { board } = context;
  const view = { title: "Roadmap", mat: true, tabs: tabs("timeline"),
    lead: "Solid bars are past work, at the times it ran. Striped bars are estimates, and a task never starts before its prerequisites finish." };
  if (!board?.tasks.length) return { ...view, body: [noTasks(context)] };
  const { tasks } = board;
  const now = Date.now();
  const past = history(tasks);
  const minutes = estimate(past.minutes);
  const dollars = estimate(past.dollars);
  const plan = schedule(tasks, now, minutes);
  const { rows, total } = breakdown(tasks, minutes, dollars);
  const scale = context.local.timelineScale ?? "auto";
  const minimum = scale === "days" ? 86_400_000 : scale === "weeks" ? 604_800_000 : 0;
  plan.to = Math.max(plan.to, plan.from + minimum);
  const targets = [...new Map(tasks.filter(task => task.milestone_due)
    .map(task => [task.milestone, Date.parse(task.milestone_due + "T00:00:00")])).entries()];
  if (scale === "milestones" && targets.length) {
    plan.from = Math.min(plan.from, ...targets.map(([, date]) => date));
    plan.to = Math.max(plan.to, ...targets.map(([, date]) => date));
  }
  const { step, marks } = ticks(plan.from, plan.to, minimum);
  const at = value => `left:${((value - plan.from) / (plan.to - plan.from)) * 100}%`;
  const axis = h("div", { class: "timeline-row axis", "aria-hidden": "true" }, h("span", {}),
    h("div", { class: "track" }, scale === "milestones" && targets.length
      ? targets.map(([name, date]) => h("span", { class: "tick", style: at(date), title: name }, when(date, 86_400_000)))
      : marks.filter(mark => Math.abs(mark - now) > (plan.to - plan.from) * 0.07)
      .map(mark => h("span", { class: "tick", style: at(mark) }, when(mark, step))),
      h("span", { class: "now", style: at(now) }, "Now")));
  const groups = new Map();
  for (const row of plan.rows) {
    const key = row.task.milestone || row.task.tags[0] || "Unassigned";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const lines = ({ task, bars, planned, note }) => h("div", { class: "timeline-row" },
    h("a", { href: `#roadmap/${task.id}` }, task.title),
    h("div", { class: "track" },
      bars.map(item => bar(plan.from, plan.to, item, running(item.status) ? "run" : "past",
        `${task.title}: ran ${exact(item.start)} to ${running(item.status) ? "now" : exact(item.end)}`)),
      planned && bar(plan.from, plan.to, planned, "estimate", `${task.title}: estimate, ${exact(planned.start)} to ${exact(planned.end)}`),
      note && h("span", { class: "small muted track-note" }, note)));
  const grouped = [...groups].flatMap(([name, rows]) => [
    h("h3", {}, name, rows[0].task.milestone_due && ` · Target ${rows[0].task.milestone_due}`),
    ...rows.map(lines),
  ]);
  const cost = past.attempts - past.reported;
  return { ...view, body: [
    h("section", { class: "card timeline", "aria-labelledby": "timeline-title" },
      h("h2", { id: "timeline-title" }, "Timeline"),
      h("label", { class: "field" }, "Scale", h("select", { onchange: event => {
        context.local.timelineScale = event.target.value;
        context.paint();
      } }, [["auto", "Automatic"], ["days", "Days"], ["weeks", "Weeks"], ["milestones", "Milestones"]]
        .map(([value, label]) => h("option", { value, selected: value === scale }, label)))),
      h("div", { class: "timeline-scroll", "data-scroll": "timeline" }, axis, grouped),
      h("p", { class: "small muted" }, plan.finish ? `Estimated to finish around ${exact(plan.finish)}.` : "No finish date until every open task has an estimate.",
        " Assumes tasks run at the same time when their prerequisites allow, and take as long as past tasks did.")),
    h("div", { class: "columns" },
      h("section", { class: "card", "aria-labelledby": "estimate-title" },
        h("h2", { id: "estimate-title" }, "Estimates"),
        h("dl", { class: "facts" },
          estimateLine("Agent time per task", minutes, minutesText, ""),
          estimateLine("Cost per task", dollars, money, past.minutes.length > past.dollars.length ? " with reported cost" : "")),
        rows.length > 0 && (total.minutes || total.dollars) && h("table", {},
          h("caption", {}, "Work left, by task"),
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Task"), h("th", { scope: "col" }, "Agent time"), h("th", { scope: "col" }, "Cost"))),
          h("tbody", {}, rows.map(row => h("tr", {}, h("th", { scope: "row" }, row.task.title),
            h("td", {}, row.minutes ? `${minutesText(row.minutes.low)} to ${minutesText(row.minutes.high)}` : "Not known"),
            h("td", {}, row.dollars ? `${money(row.dollars.low)} to ${money(row.dollars.high)}` : "Not known")))),
          h("tfoot", {}, h("tr", {}, h("th", { scope: "row" }, "Total"),
            h("td", {}, total.minutes ? `${minutesText(total.minutes.low)} to ${minutesText(total.minutes.high)}` : "Not known"),
            h("td", {}, total.dollars ? `${money(total.dollars.low)} to ${money(total.dollars.high)}` : "Not known")))),
        rows.length > 0 && !total.minutes && !total.dollars && h("p", { class: "muted" }, `${rows.length} ${rows.length === 1 ? "task is" : "tasks are"} left, with no estimate yet.`)),
      h("section", { class: "card", "aria-labelledby": "spent-title" },
        h("h2", { id: "spent-title" }, "Measured spend"),
        h("p", { class: "big" }, money(past.spent)),
        h("p", {}, `Reported by ${past.reported} of ${past.attempts} finished ${past.attempts === 1 ? "attempt" : "attempts"}.`),
        cost > 0 && h("p", { class: "note pink" }, `${cost} ${cost === 1 ? "attempt" : "attempts"} did not report cost, so that spend is unknown and not counted.`),
        h("p", { class: "small muted" }, "Measured spend is what runners reported. It is never mixed with estimates."))),
    h("details", { class: "card", "data-key": "timeline-list" }, h("summary", {}, "View as a list"),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Task"), h("th", { scope: "col" }, "Ran"), h("th", { scope: "col" }, "Estimate"))),
        h("tbody", {}, plan.rows.map(({ task, bars, planned, note }) => h("tr", {}, h("th", { scope: "row" }, task.title),
          h("td", {}, bars.length ? bars.map(item => `${exact(item.start)} to ${running(item.status) ? "now" : exact(item.end)}`).join("; ") : "Not run"),
          h("td", {}, planned ? `${exact(planned.start)} to ${exact(planned.end)}${note ? `. ${note}` : ""}` : note || (task.done ? "Done" : "Finished, waiting for review"))))))),
  ] };
}
