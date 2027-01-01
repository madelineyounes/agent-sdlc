import { agentsView } from "./agents.mjs";
import { coordinatorRequest, flushDrafts, saveDraft } from "./api.mjs";
import { brainstormView } from "./brainstorm.mjs";
import { buildView } from "./build.mjs";
import { h, replaceView } from "./dom.mjs";
import { active } from "./format.mjs";
import { healthView } from "./health.mjs";
import { learnView } from "./learn.mjs";
import { libraryView } from "./library.mjs";
import { mergeView, selectedCandidate } from "./merge.mjs";
import { needsView } from "./needs.mjs";
import { overviewView } from "./overview.mjs";
import { planView } from "./plan.mjs";
import { repositoryView } from "./repository.mjs";
import { researchView } from "./research.mjs";
import { dependenciesView, roadmapView, timelineView } from "./roadmap.mjs";
import { save, saved, settingsView } from "./settings.mjs";
import { emptyState, loadingState, sidebar } from "./shell.mjs";
import { specView } from "./spec.mjs";
import { uiView } from "./ui.mjs";

const views = new Map(Object.entries({
  roadmap: roadmapView, dependencies: dependenciesView, timeline: timelineView, agents: agentsView, health: healthView, build: buildView,
  needs: needsView, merge: mergeView, plan: planView, settings: settingsView, ui: uiView,
  overview: overviewView, brainstorm: brainstormView, research: researchView, specs: specView,
  learn: learnView, library: libraryView,
  repository: repositoryView,
}));
const id = new URLSearchParams(location.search).get("project");
const app = document.querySelector("#app");
const failure = document.querySelector("#failure");
const status = document.querySelector("#status");
let timer;
let shown = "";

const context = {
  local: {}, runners: [], library: [], proposals: [], libraryProjects: [], board: null, plan: null, needs: [], build: null, routes: null, reviewMap: null,
  brainstorm: null, sketch: null,
  request: (url, body) => coordinatorRequest(url, { project: id, revision: context.board?.spec.number, ...body }),
  query: (url, values) => coordinatorRequest(`${url}?${new URLSearchParams({ project: id, revision: context.board.spec.number, ...values })}`),
  fail: error => { failure.textContent = error.message; },
  say: text => { status.textContent = text; },
  go: view => { location.hash = view; },
  chooseRunner(runner) {
    context.runner = runner;
    save("runner", runner);
    paint();
  },
  paint: (finished = "") => paint(finished),
  reload: () => load(),
  act,
  saveRoutes,
};

// Routes belong to every project, so they are saved on their own and not with the board.
async function saveRoutes(config, form = "") {
  failure.textContent = "";
  app.inert = true;
  try {
    context.routes = await coordinatorRequest("/api/routes", { revision: context.routes.revision, config });
    status.textContent = "Saved";
    app.inert = false;
    paint(form);
    // The board shows Routes under Run with, and waiting tasks may now start.
    await load().catch(() => {});
  } catch (error) {
    app.inert = false;
    context.routes = await coordinatorRequest("/api/routes").catch(() => context.routes);
    paint();
    context.fail(error);
  }
}

function showSyncFailure() {
  const waiting = context.board.tasks.filter(task => task.github_links.some(link => link.stale));
  const notice = document.getElementById("sync-failure");
  if (!waiting.length) {
    notice?.remove();
    return;
  }
  const markdown = waiting.map(task => {
    const draft = task.issue_draft;
    return "## " + (draft?.title || task.title) + "\n\n" + (draft?.body || task.goal || task.title) +
      "\n\n" + task.github_links.map(link => link.url).join("\n");
  }).join("\n\n");
  const retry = async () => {
    for (const task of waiting) {
      const url = kind => task.github_links.find(link => link.kind === kind)?.url ?? "";
      if (!await act("/api/task-github-links", { id: task.id, issue: url("issue"), pull: url("pull") })) break;
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(markdown);
      context.say("Issues copied");
    } catch {
      failure.textContent = "Clipboard access failed. Select and copy the Markdown below.";
      document.getElementById("sync-failure").append(h("textarea", { readonly: true }, markdown));
    }
  };
  const next = h("section", { class: "card stack", id: "sync-failure", role: "alert" },
    h("strong", {}, "GitHub sync failed"), h("p", {}, waiting.map(task => task.title).join(", ")),
    h("div", { class: "row" }, h("button", { class: "button", onclick: retry }, "Try again"),
      h("button", { class: "button", onclick: copy }, "Copy issues as Markdown")));
  if (notice) notice.replaceWith(next);
  else document.querySelector("#main").prepend(next);
}

async function act(url, body, form = "") {
  failure.textContent = "";
  app.inert = true;
  try {
    context.board = url === "/api/task-issue-publication" && body.action === "save"
      ? await saveDraft(url, { project: id, revision: context.board.spec.number, ...body })
      : await context.request(url, body);
    context.needs = context.board.needs;
    status.textContent = "Saved";
    app.inert = false;
    paint(form);
    return true;
  } catch (error) {
    app.inert = false;
    // Part of the request can be saved, such as an answer whose work did not restart.
    await load().catch(() => {});
    context.fail(error);
    return false;
  } finally {
    watch();
  }
}

function route() {
  const [view, ...rest] = location.hash.slice(1).split("/");
  return views.has(view) ? [view, ...rest] : ["roadmap"];
}

function paint(finished = "") {
  context.route = route();
  const [name] = context.route;
  const show = views.has(name) ? views.get(name) : roadmapView;
  const view = show(context);
  const { board, project, needs } = context;
  const tasks = board?.tasks ?? [];
  const hosts = new Map([["This computer", []]]);
  for (const model of context.routes?.config.models ?? []) {
    const name = model.host === "hosted" ? "Hosted" : model.url || "This computer";
    if (!hosts.has(name)) hosts.set(name, []);
  }
  for (const task of tasks) {
    const current = task.attempts[0];
    if (!current || !active.includes(current.status)) continue;
    const host = current.host === "hosted" ? "Hosted" : current.address || "This computer";
    if (!hosts.has(host)) hosts.set(host, []);
    hosts.get(host).push({ id: current.id, title: task.title });
  }
  const heading = h("div", {}, view.kicker, h("h1", { tabindex: -1 }, view.heading ?? view.title), view.lead && h("p", { class: "muted" }, view.lead));
  document.title = `${view.title} · ${project.name} · Arachne`;
  replaceView(app, [
    sidebar(project, ["dependencies", "timeline"].includes(name) ? "roadmap" : name === "health" ? "agents" : name, {
      hosts: [...hosts], checkout: board?.checkout,
      running: tasks.filter(({ state }) => state === "In progress").length,
      needs: needs.length,
      ready: needs.filter(({ kind }) => kind === "merge").length,
    }),
    h("div", { class: "mat" },
      h("header", { class: "bar" }, h("span", {}, `${project.name} / ${view.title}`),
        h("div", { class: "row" }, view.note && h("span", {}, view.note), view.actions)),
      board?.budget?.reached && h("p", { class: "note", role: "alert" },
        `Project spending reached ${board.budget.share}% of $${board.budget.amount}. `,
        board.budget.behavior === "pause" ? "Work paused. " : "", h("a", { href: "#settings/budgets" }, "Review budget")),
      h("main", { class: view.mat ? "on-mat" : "sheet", id: "main" }, view.mat ? [heading, view.tabs, view.body] : [view.tabs, heading, view.body])),
  ], finished);
  if (board?.tasks.some(task => task.github_links.some(link => link.stale))) showSyncFailure();
  if (name === "settings" && context.route[1] && !finished) {
    document.getElementById("settings-" + context.route[1])?.scrollIntoView({ block: "nearest" });
  }
}

async function load() {
  const query = new URLSearchParams({ project: id });
  const drafts = await flushDrafts(id).catch(error => {
    if (error instanceof TypeError) throw error;
    context.fail(new Error("Draft retained in this browser. " + error.message));
    return {};
  });
  if (drafts.sketch) delete context.local.board;
  Object.assign(context, drafts);
  if (Object.keys(drafts).length) context.say("Offline drafts saved");
  const spec = await coordinatorRequest(`/api/spec?${query}`);
  context.spec = spec;
  if (spec.approved) {
    query.set("revision", spec.approved.number);
    context.board = await coordinatorRequest(`/api/tasks?${query}`);
    context.needs = context.board.needs;
    // Reading worktrees costs more than the board, so only Build asks for it.
    context.build = route()[0] === "build" ? await coordinatorRequest(`/api/build?${query}`) : null;
    const selected = route()[0] === "merge" && selectedCandidate(context.board, route());
    if (selected) {
      const commit = context.board.reviews[selected.id].commit;
      context.reviewMap = { commit, ...await context.query("/api/reviews", { task: selected.id, commit, impact: 1 }) };
    } else context.reviewMap = null;
    // Settings and Agent health also ask the local model servers what they have, so only they load the routes.
    if (["settings", "health"].includes(route()[0])) context.routes = await coordinatorRequest("/api/routes");
  } else {
    const { projects } = await coordinatorRequest("/api/overview");
    context.board = null;
    context.needs = projects.find(project => project.id === id)?.needs ?? [];
  }
  if (route()[0] === "library" && !context.libraryBusy) {
    const { items, proposals, projects } = await coordinatorRequest("/api/library");
    if (!context.libraryBusy) Object.assign(context, { library: items, proposals, libraryProjects: projects });
  }
  const now = JSON.stringify([context.sketch?.version, context.brainstorm?.version, context.spec, context.board, context.needs, context.build, context.routes, context.reviewMap, context.library, context.proposals, context.libraryProjects]);
  if (now !== shown || !context.route) {
    shown = now;
    paint();
  }
}

// Work moves on its own, so look often while something runs and rarely otherwise.
function watch() {
  clearTimeout(timer);
  const { tasks = [], reviews = {} } = context.board ?? {};
  const busy = tasks.some(({ attempts: [latest] }) => active.includes(latest?.status))
    || Object.values(reviews).some(review => review.busy || review.prototype?.running)
    || Object.values(context.build?.previews ?? {}).some(preview => preview.running);
  timer = setTimeout(refresh, busy ? 2000 : 15000);
}

async function refresh() {
  if (app.inert || document.querySelector("dialog[open]")) return watch();
  try {
    await load();
    if (failure.dataset.offline) {
      delete failure.dataset.offline;
      failure.textContent = "";
    }
  } catch (error) {
    failure.dataset.offline = "true";
    failure.textContent = error instanceof TypeError
      ? "Arachne is not answering. Saved work is safe. Start it again, and this page will catch up."
      : error.message;
  }
  return watch();
}

addEventListener("hashchange", () => {
  failure.textContent = "";
  const [before, part] = context.route ?? [];
  paint();
  if ((["build", "settings", "health", "library"].includes(context.route[0]) && before !== context.route[0]) || context.route[0] === "merge") refresh();
  const [name, selected] = context.route;
  if (context.project) save("lastView", location.hash.slice(1) || "overview");
  // Move to what was opened, so a keyboard or screen reader starts there.
  if (name === "settings" && selected) document.getElementById("settings-" + selected)?.scrollIntoView();
  if (name === "roadmap" && selected && selected !== part) {
    const panel = document.querySelector("#task-panel-title");
    panel?.scrollIntoView({ block: "start" });
    (document.querySelector("#roadmap-new") ?? (selected === "new" ? document.querySelector("#task-title") : panel))?.focus({ preventScroll: true });
  } else if (name === "library" && selected) {
    document.getElementById(selected)?.focus();
  } else if (name !== before) {
    scrollTo(0, 0);
    document.querySelector("h1").focus({ preventScroll: true });
  }
});
addEventListener("focus", refresh);
addEventListener("online", refresh);

app.replaceChildren(h("main", { class: "sheet" }, loadingState()));
try {
  const query = new URLSearchParams({ project: id ?? "" });
  const [{ project, brainstorm, sketch }, { runners }, { items, proposals, projects: libraryProjects }, { plan }] = await Promise.all([
    coordinatorRequest(`/api/projects?${query}`), coordinatorRequest("/api/runners"),
    coordinatorRequest("/api/library"), coordinatorRequest(`/api/plan?${query}`),
  ]);
  const found = runners.filter(({ available, requires_route }) => available && !requires_route).map(runner => runner.id);
  const needsRoute = runners.some(({ available, requires_route }) => available && requires_route);
  const usual = found.find(name => name !== "scripted") ?? (needsRoute ? "route" : found[0]) ?? "";
  const runner = [...found, "route"].includes(saved("runner")) ? saved("runner") : usual;
  Object.assign(context, { project, brainstorm, sketch, runners, library: items, proposals, libraryProjects, plan, runner });
  await load();
  save("lastProject", project.id);
  save("lastView", location.hash.slice(1) || "overview");
  watch();
} catch (error) {
  app.replaceChildren(h("main", { class: "sheet" }, h("h1", {}, "This project did not open"),
    emptyState("Your saved work is safe", error.message, h("a", { class: "primary", href: "/web/index.html" }, "All projects"))));
}
