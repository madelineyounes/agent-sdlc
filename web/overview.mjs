import { editorLink } from "./agents.mjs";
import { h } from "./dom.mjs";
import { checkSummary, clock, mergeable, money, shortCommit, statuses } from "./format.mjs";
import { prototypeCard } from "./merge.mjs";
import { emptyState } from "./shell.mjs";
import { breakdown, estimate, history, minutesText, schedule } from "./timeline.mjs";

// Add up how long attempts ran and what the runners said they cost.
export function projectTotals(tasks, now = new Date().toISOString()) {
  const attempts = tasks.flatMap(({ attempts: all }) => all);
  const minutes = attempts.reduce((sum, { created_at: from, finished_at: to }) =>
    sum + (from ? Math.max(0, (Date.parse(to || now) - Date.parse(from)) / 60000) : 0), 0);
  const measured = attempts.filter(({ dollars }) => dollars !== null && dollars !== undefined);
  return {
    attempts: attempts.length,
    minutes: Math.round(minutes),
    dollars: measured.reduce((sum, { dollars }) => sum + dollars, 0),
    unmeasured: attempts.length - measured.length,
  };
}

export function hoursText(minutes) {
  if (minutes < 60) return `${minutes} min`;
  const [days, hours] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24];
  return days ? `${days} d ${hours} h` : `${hours} h ${minutes % 60} min`;
}

export function projectEstimates(tasks, now = Date.now()) {
  const past = history(tasks);
  const minutes = estimate(past.minutes);
  const dollars = estimate(past.dollars);
  const { rows, total } = breakdown(tasks, minutes, dollars);
  const plan = schedule(tasks, now, minutes);
  const { unmeasured } = projectTotals(tasks, new Date(now).toISOString());
  const minutesLeft = rows.length === 0 ? 0 : plan.finish === null ? null : Math.max(0, (plan.finish - now) / 60000);
  const remaining = rows.length === 0 ? { low: 0, high: 0 } : total.dollars;
  const totalSpend = remaining && !unmeasured ? { low: past.spent + remaining.low, high: past.spent + remaining.high } : null;
  return { minutesLeft, totalSpend, unmeasured };
}

export function needLink(need) {
  if (need.kind === "spec") return "#specs";
  return `#${need.kind === "merge" ? "merge" : "needs"}/${need.task}`;
}

// The latest things that happened to any attempt, newest first.
export function recentActivity(tasks, count = 6) {
  return tasks.flatMap(task => task.attempts.flatMap(({ events }) => events.map(([kind, message, at]) => ({ task, kind, message: message || kind.replaceAll("_", " "), at }))))
    .sort((one, two) => two.at.localeCompare(one.at)).slice(0, count);
}

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

function stat(label, value, ...detail) {
  return h("div", { class: "card stat" }, h("p", { class: "small muted" }, label), h("p", { class: "figure" }, value), detail);
}

function stateBar(tasks) {
  const counts = statuses.map(state => [state, tasks.filter(task => task.state === state).length]).filter(([, count]) => count);
  return h("section", { class: "stack", "aria-labelledby": "states-title" },
    h("h2", { id: "states-title", class: "eyebrow" }, `${plural(tasks.length, "task")} from the approved spec`),
    h("ul", { class: "plain states" }, counts.map(([state, count]) => h("li", { "data-state": state, style: `flex-grow: ${count}` },
      h("i", { "aria-hidden": "true" }), h("span", { class: "small" }, `${state} · ${count}`)))));
}

function readyCard(context) {
  const { board, needs } = context;
  const need = needs.find(({ kind }) => kind === "merge");
  const review = need && board.reviews[need.task];
  const task = need && board.tasks.find(({ id }) => id === need.task);
  return h("section", { class: "card stack", "aria-labelledby": "ready-title" }, h("h2", { id: "ready-title", class: "eyebrow" }, "Ready to merge"),
    need ? [
      h("h3", { class: "figure" }, review?.commit ? `Commit ${shortCommit(review.commit)}` : task.title),
      h("p", { class: "muted" }, task.title),
      review && h("span", { class: mergeable(review) ? "pill pass" : "pill" }, checkSummary(review)),
      review?.checks.some(check => check.required !== false) && h("ul", { class: "plain" }, review.checks.filter(check => check.required !== false).map(check => h("li", {}, `${check.name} · ${check.status === "unapproved" ? "needs approval" : check.status === "missing" ? "not run" : check.status}`))),
      h("div", { class: "row" }, h("a", { class: "primary", href: needLink(need) }, "Review and merge")),
      review && prototypeCard(task, review, context),
    ] : h("p", { class: "muted" }, "Nothing is waiting to merge. Finished work shows here once its checks run."));
}

function needsCard(needs) {
  return h("section", { class: "card stack", "aria-labelledby": "overview-needs-title" },
    h("h2", { id: "overview-needs-title", class: "eyebrow" }, "Needs you ", needs.length > 0 && h("span", { class: "pill wait" }, `${needs.length} to decide`)),
    needs.length ? h("ul", { class: "plain" }, needs.slice(0, 4).map(need => h("li", {},
      h("a", { class: "card pick", href: needLink(need) }, h("strong", {}, need.title), h("span", { class: "small muted" }, need.detail)))))
      : h("p", { class: "muted" }, "Nothing needs you."),
    needs.length > 0 && h("a", { href: "#needs" }, "Review decisions"));
}

function activity(tasks) {
  const rows = recentActivity(tasks);
  return h("section", { class: "card stack", "aria-labelledby": "activity-title" }, h("h2", { id: "activity-title", class: "eyebrow" }, "Recent activity"),
    rows.length ? h("ul", { class: "plain trace activity" }, rows.map(({ task, message, at }) =>
      h("li", {}, h("span", { class: "muted" }, clock(at)), h("span", {}, `${task.title}: ${message}`))))
      : h("p", { class: "muted" }, "No attempt has run yet. Start a task from the roadmap."));
}

export function overviewView(context) {
  const { project, spec, board, needs } = context;
  const repository = project.repository.replace(/^https:\/\/github\.com\//i, "") || "No repository yet";
  const revision = spec?.approved ? `Spec revision ${spec.approved.number} approved` : spec?.latest ? `Spec revision ${spec.latest.number} is a draft` : "No spec yet";
  const view = { title: "Overview", heading: project.name, lead: `${repository} · ${revision}`,
    actions: [board?.checkout && editorLink(board.checkout), h("a", { class: "button", href: "/web/index.html#new-project" }, "New project"),
      h("a", { class: "button", href: "/web/index.html#attach" }, "Attach repository")] };
  if (!board) {
    return { ...view, body: [
      emptyState("Nothing woven yet", "Start with notes and a sketch, then write the spec. Work starts once you approve it.",
        h("a", { class: "primary", href: "#brainstorm" }, "Open Brainstorm"), h("a", { class: "button", href: "#specs" }, "Open Specs")),
      needs.length > 0 && needsCard(needs)] };
  }
  const { tasks } = board;
  const totals = projectTotals(tasks);
  const { minutesLeft, totalSpend } = projectEstimates(tasks);
  const done = tasks.filter(task => task.done).length;
  const breakdown = statuses.filter(state => state !== "Done").map(state => [state, tasks.filter(task => task.state === state).length])
    .filter(([, count]) => count).map(([state, count]) => `${count} ${state.toLowerCase()}`).join(" · ");
  return { ...view, body: [
    h("div", { class: "stats" },
      stat("Tasks done", `${done} of ${tasks.length}`, h("div", { class: "meter" }, h("i", { style: `width:${tasks.length ? done / tasks.length * 100 : 0}%` })),
        breakdown && h("p", { class: "small muted" }, breakdown)),
      stat("Waiting on you", String(needs.length), h("p", { class: "small muted" }, `${needs.filter(({ kind }) => kind === "merge").length} ready to merge`)),
      stat("Time so far", hoursText(totals.minutes), h("p", { class: "small muted" }, `Across ${plural(totals.attempts, "attempt")}`),
        h("p", { class: "small" }, "Estimated time left: ", minutesLeft === null ? "Not known yet" : minutesLeft === 0 ? "None" : minutesText(minutesLeft))),
      stat("Spend so far", money(totals.dollars), h("p", { class: "small muted" }, totals.unmeasured
        ? `${plural(totals.unmeasured, "attempt")} reported no cost, such as local runs` : "Every attempt reported its cost"),
        h("p", { class: "small" }, "Estimated total spend: ", totalSpend ? `${money(totalSpend.low)} to ${money(totalSpend.high)}` : "Not known yet"),
        h("a", { class: "small", href: "#timeline" }, "See Timeline estimates"))),
    tasks.length > 0 && stateBar(tasks),
    h("div", { class: "columns" }, readyCard(context), needsCard(needs)),
    activity(tasks)] };
}
