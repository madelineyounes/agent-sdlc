import { facts, h } from "./dom.mjs";
import { active, mergeable, money } from "./format.mjs";
import { emptyState } from "./shell.mjs";
import { PROVIDER_NAMES, serverFor } from "./routes.mjs";
import { minutesText } from "./timeline.mjs";

// A local model runs on Ollama unless it says otherwise. Hosted has no provider.
const providerOf = ({ host = "", provider = "" }) => host === "local" ? provider || "ollama" : "";

// A route is a runner, a model, and where the model runs. An attempt the builder
// started with a runner of their choice has no model, so it uses the runner's default.
export const routeKey = item => `${item.runner_id || item.runner}|${item.model ?? ""}|${item.host ?? ""}|${providerOf(item)}`;

const finished = attempt => !active.includes(attempt.status) && !["needs_input", "paused"].includes(attempt.status);
const failed = attempt => ["failed", "interrupted"].includes(attempt.status) || attempt.result?.outcome === "error";
const asked = attempt => Boolean(attempt.decision) || attempt.status === "needs_input";

// Whether this attempt's commit passed the task's checks or was approved.
export function verified(task, attempt, review) {
  const commit = attempt.result?.commit;
  if (!commit) return false;
  if (task.approved_commit && task.approved_commit === commit) return true;
  return review?.attempt === attempt.id && mergeable(review);
}

export function median(values) {
  if (!values.length) return null;
  const sorted = [...values].sort((one, two) => one - two);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function minutes(attempt) {
  const start = Date.parse(attempt.created_at);
  const end = Date.parse(attempt.finished_at);
  return Number.isFinite(start) && Number.isFinite(end) && end >= start ? (end - start) / 60_000 : null;
}

// The configured routes for implementation in this project, in the order they are tried.
export function configuredRoutes(config, project) {
  if (!config) return [];
  const own = config.projects?.[project]?.routes?.implementation ?? [];
  const entries = own.length ? own : config.routes?.implementation ?? [];
  return entries.map((entry, index) => {
    const model = config.models.find(({ key }) => key === entry.model);
    return model && { ...entry, modelId: model.model, host: model.host, provider: model.provider ?? "", url: model.url ?? "", order: index + 1, of: entries.length,
      paused: (config.paused ?? []).some(pair => pair.runner === entry.runner && pair.model === entry.model) };
  }).filter(Boolean);
}

// One row per route that ran here or is set up, with what is known about it. Null is unknown.
export function routeHealth(tasks, reviews, { config = null, project = "", runners = [], servers = null } = {}) {
  const rows = new Map();
  const row = (runner, model, host, provider = "", url = "") => {
    const key = routeKey({ runner, model, host, provider });
    if (!rows.has(key)) {
      rows.set(key, { key, runner, model, host, provider: providerOf({ host, provider }), url,
        attempts: [], tasks: new Set(), first: [], verifiedTasks: new Set(), route: null });
    }
    return rows.get(key);
  };
  for (const task of tasks) {
    const oldest = task.attempts.at(-1);
    for (const attempt of task.attempts) {
      const found = row(attempt.runner_id || attempt.runner, attempt.model, attempt.host, attempt.provider, attempt.address);
      found.attempts.push(attempt);
      found.tasks.add(task.id);
      if (attempt === oldest) found.first.push(verified(task, attempt, reviews[task.id]));
      if (verified(task, attempt, reviews[task.id])) found.verifiedTasks.add(task.id);
    }
  }
  for (const route of configuredRoutes(config, project)) {
    const found = row(route.runner, route.modelId, route.host, route.provider);
    found.route = route;
    // The address in Settings is the one routing asks now.
    found.url = route.url;
  }
  return [...rows.values()].map(found => {
    const runner = runners.find(({ id }) => id === found.runner);
    const done = found.attempts.filter(finished);
    // Newest first, as each task lists them.
    const recent = [...done].sort((one, two) => two.created_at.localeCompare(one.created_at));
    const times = done.map(minutes).filter(value => value !== null);
    const spend = done.map(({ dollars }) => dollars);
    const cost = !found.verifiedTasks.size || spend.some(value => value === null || value === undefined)
      ? null : spend.reduce((sum, value) => sum + value, 0) / found.verifiedTasks.size;
    let streak = 0;
    while (streak < recent.length && failed(recent[streak])) streak += 1;
    const result = {
      key: found.key, runner: found.runner, model: found.model, host: found.host, provider: found.provider, route: found.route,
      name: runner?.name ?? found.runner,
      attempts: found.attempts.length,
      tasks: [...found.tasks],
      firstTime: found.first.length ? { passed: found.first.filter(Boolean).length, of: found.first.length } : null,
      asked: found.attempts.length ? found.attempts.filter(asked).length : null,
      medianMinutes: median(times),
      costPerVerified: cost,
      failedStreak: streak,
      latest: recent[0] ?? null,
    };
    const server = found.host === "local" && servers ? serverFor(servers, found.provider, found.url) : null;
    return { ...result, ...condition(result, runner, server) };
  }).sort((one, two) => (one.route?.order ?? 99) - (two.route?.order ?? 99) || two.attempts - one.attempts || one.key.localeCompare(two.key));
}

// What is wrong with a route, if anything, and what the builder can do next.
function condition(row, runner, server) {
  if (row.route?.paused) return { status: "Paused", problem: "You paused this route. Routing passes over it.", next: "resume" };
  if (runner && !runner.available) {
    return { status: "Offline", problem: `${runner.name} is not available here. ${runner.detail || ""}`.trim(), next: "settings" };
  }
  if (server && !server.running) {
    const key = server.provider === "unsloth" ? " and check that AGENT_SDLC_UNSLOTH_API_KEY is its API key" : "";
    const where = server.url ? ` at ${server.url}` : `: ${server.error}`;
    return { status: "Offline", problem: `${server.name} is not running${where}. Start it${key}, then reload this page.`, next: "settings" };
  }
  if (server?.running && row.model && !server.models.includes(row.model)) {
    const fix = server.provider === "unsloth" ? `Load ${row.model} in Unsloth` : `Run ollama pull ${row.model}`;
    const verb = server.provider === "unsloth" ? "loaded" : "installed";
    return { status: "Offline", problem: `${row.model} is not ${verb} in ${server.name}. ${fix}, then reload this page.`, next: "settings" };
  }
  if (row.failedStreak >= 2) {
    const note = row.latest?.result?.note || row.latest?.events?.at(-1)?.[1] || "";
    return { status: "Degraded", problem: `Failed its last ${row.failedStreak} attempts.${note ? ` Latest: ${note}` : ""}`, next: "pause" };
  }
  if (!row.attempts) return { status: "Not tried", problem: "", next: "" };
  return { status: "Healthy", problem: "", next: "" };
}

// Tasks that ran on more than one route, which are the only fair comparisons.
export function sharedTasks(tasks) {
  return tasks.map(task => ({ task, routes: new Set(task.attempts.map(routeKey)) }))
    .filter(({ routes }) => routes.size > 1)
    .map(({ task, routes }) => ({ task, routes: routes.size }));
}

export function routeLabel({ name, model, host, provider = "" }) {
  const through = PROVIDER_NAMES[provider] ? ` through ${PROVIDER_NAMES[provider]}` : "";
  const where = host === "local" ? `on this computer${through}` : host === "hosted" ? "hosted" : "where it ran is not recorded";
  return `${name} · ${model || "its default model"} · ${where}`;
}

const unknown = value => value === null || value === undefined;
const style = { Healthy: "pass", Degraded: "fail", Offline: "fail", Paused: "wait", "Not tried": "" };

// Pause or resume a route. The routes are saved as a new revision, like Settings.
export function togglePaused(config, runner, model) {
  const next = structuredClone(config);
  const paused = next.paused ?? [];
  const on = paused.some(pair => pair.runner === runner && pair.model === model);
  next.paused = on ? paused.filter(pair => !(pair.runner === runner && pair.model === model)) : [...paused, { runner, model }];
  if (!next.paused.length) delete next.paused;
  return next;
}

function cells(row) {
  return [
    h("td", {}, row.attempts),
    h("td", {}, row.firstTime ? `${row.firstTime.passed} of ${row.firstTime.of}` : "Unknown"),
    h("td", {}, unknown(row.asked) ? "Unknown" : `${row.asked} of ${row.attempts}`),
    h("td", {}, unknown(row.medianMinutes) ? "Unknown" : minutesText(row.medianMinutes)),
    h("td", {}, money(row.costPerVerified)),
  ];
}

function selectedCard(row, context, shared) {
  const { routes, saveRoutes } = context;
  const label = routeLabel(row);
  const pause = row.route && routes && h("button", { class: row.route.paused ? "primary" : "button", type: "button",
    onclick: () => saveRoutes(togglePaused(routes.config, row.route.runner, row.route.model)) },
  row.route.paused ? "Resume route" : "Pause route");
  const compare = shared.find(({ task }) => row.tasks.includes(task.id));
  return h("section", { class: "card stack", "aria-labelledby": "route-title" },
    h("p", { class: "muted" }, "Selected route"),
    h("h2", { id: "route-title" }, label),
    facts([
      ["Status", h("span", { class: `pill ${style[row.status]}` }, row.status)],
      ["Problem", row.problem],
      ["Order", row.route ? `Route ${row.route.order} of ${row.route.of} for implementation in this project` : "Not in this project's routes. It ran because you chose its runner."],
      ["Latest attempt", row.latest && `${row.latest.status} · ${new Date(row.latest.created_at).toLocaleString()}`],
      ["Cost", unknown(row.costPerVerified) ? "Unknown until every attempt reports its cost and a task is verified." : ""],
    ]),
    h("div", { class: "row" }, pause,
      h("a", { class: "button", href: "#settings" }, row.next === "settings" ? "Fix it in Settings" : "Change the fallback order"),
      compare && h("a", { class: "button", href: `#health/compare/${compare.task.id}` }, `Compare on ${compare.task.title}`)),
    !row.route && h("p", { class: "small muted" }, "Only routes set up in Settings can be paused."));
}

function comparison(task, context) {
  const { board } = context;
  const { project, runners, routes } = context;
  const rows = routeHealth([task], board.reviews, { config: routes?.config, project: project.id, runners, servers: routes?.servers })
    .filter(row => row.attempts);
  return h("section", { class: "card stack", "aria-labelledby": "compare-title" },
    h("h2", { id: "compare-title" }, `${task.title} on ${rows.length} route${rows.length === 1 ? "" : "s"}`),
    h("p", { class: "small muted" }, "The same task with the same checks, so these numbers can be compared."),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Route", "Attempts", "Passed first time", "Asked you", "Median time", "Cost per verified task"].map(name => h("th", { scope: "col" }, name)))),
      h("tbody", {}, rows.map(row => h("tr", {}, h("th", { scope: "row" }, routeLabel(row)), cells(row)))))),
    h("a", { href: "#health" }, "Back to Agent health"));
}

export function tabs(current) {
  return h("nav", { class: "tabs", "aria-label": "Agents views" },
    [["agents", "Attempts"], ["health", "Health"]].map(([view, text]) =>
      h("a", { href: `#${view}`, "aria-current": view === current && "page" }, text)));
}

export function healthView(context) {
  const { board, route, project, runners, routes } = context;
  const view = { title: "Agents", heading: "Agent health", tabs: tabs("health"),
    lead: "How each route is doing in this project: a route is a runner, a model, and where the model runs." };
  const tasks = board?.tasks ?? [];
  const rows = routeHealth(tasks, board?.reviews ?? {}, { config: routes?.config, project: project.id, runners, servers: routes?.servers });
  if (!rows.length) {
    return { ...view, body: [emptyState("No routes yet", "Start a task, or set up routes in Settings, and each route's health appears here.",
      h("a", { class: "primary", href: "#settings" }, "Set up routes"))] };
  }
  const shared = sharedTasks(tasks);
  if (route[1] === "compare") {
    const task = tasks.find(({ id }) => id === route[2]);
    if (task) return { ...view, body: [comparison(task, context)] };
  }
  const selected = rows.find(({ key }) => key === decodeURIComponent(route[1] ?? "")) ?? rows.find(({ problem }) => problem) ?? rows[0];
  const attention = rows.filter(({ status }) => ["Degraded", "Offline"].includes(status));
  const ran = rows.filter(({ attempts }) => attempts).length;
  return {
    ...view,
    note: `${rows.reduce((sum, row) => sum + row.attempts, 0)} attempts on ${ran} route${ran === 1 ? "" : "s"}`,
    body: [
      !routes && h("p", { class: "note" }, "Checking routes and local model servers."),
      attention.length > 0 && h("section", { class: "note pink", role: "status", "aria-labelledby": "attention-title" },
        h("strong", { id: "attention-title" }, `${attention.length} route${attention.length === 1 ? " needs" : "s need"} attention. `),
        attention.map(row => `${routeLabel(row)}: ${row.problem} `)),
      h("div", { class: "card table-card scroll", "data-scroll": "health" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Route", "Status", "Attempts", "Passed first time", "Asked you", "Median time", "Cost per verified task"].map(name => h("th", { scope: "col" }, name)))),
        h("tbody", {}, rows.map(row => h("tr", { "data-current": row === selected },
          h("th", { scope: "row" }, h("a", { href: `#health/${encodeURIComponent(row.key)}`, "aria-current": row === selected && "true" }, routeLabel(row))),
          h("td", {}, h("span", { class: `pill ${style[row.status]}` }, row.status)),
          cells(row)))))),
      h("div", { class: "columns" },
        selectedCard(selected, context, shared),
        h("section", { class: "card stack", "aria-labelledby": "care-title" },
          h("h2", { id: "care-title" }, "Read with care"),
          h("p", {}, "Routes ran different tasks, so these numbers are not a fair race. Compare routes on the same task with the same checks first."),
          shared.length
            ? h("ul", { class: "plain stack" }, shared.map(({ task, routes: count }) => h("li", {},
              `${task.title} ran on ${count} routes. `, h("a", { href: `#health/compare/${task.id}` }, `Compare routes on ${task.title}`))))
            : h("p", { class: "muted" }, "No task has run on more than one route yet."))),
    ],
  };
}
