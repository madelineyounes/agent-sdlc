import { field, h } from "./dom.mjs";

export const PROVIDER_NAMES = { ollama: "Ollama", unsloth: "Unsloth" };

// The server a local model uses: its own address, else its provider's default.
export function serverFor(servers, provider = "ollama", url = "") {
  return servers.find(server => server.provider === provider && (url ? server.url === url : server.default)) ?? null;
}

// What the Runs choice means for a model. Local models name their server.
export function hostChoice(value, url = "") {
  if (value === "hosted") return { host: "hosted" };
  return { host: "local", provider: value === "unsloth" ? "unsloth" : "ollama", url: url.trim() };
}

const whereText = model => model.host === "local" ? PROVIDER_NAMES[model.provider ?? "ollama"] : model.host;

function serverText(server) {
  if (!server.url) return `${server.name}: ${server.error}`;
  const count = server.models.length;
  const key = server.provider === "unsloth" && !server.key ? " AGENT_SDLC_UNSLOTH_API_KEY is not set." : "";
  return server.running
    ? `${server.name} is running at ${server.url} with ${count} model${count === 1 ? "" : "s"}${count ? `: ${server.models.join(", ")}` : ""}.${key}`
    : `${server.name} is not running at ${server.url}. Its routes are skipped until it is.${key}`;
}

// Every change makes a new copy, so a refused save leaves the shown routes alone.
const copy = config => structuredClone(config);
const scoped = (config, project) => project ? (config.projects[project] ??= { local_only: false, routes: {} }).routes : config.routes;

export function withModel(config, model) {
  const next = copy(config);
  next.models = [...next.models.filter(({ key }) => key !== model.key), model];
  return next;
}

export function withoutModel(config, key) {
  const next = copy(config);
  next.models = next.models.filter(model => model.key !== key);
  const prune = routes => {
    for (const role of Object.keys(routes)) {
      routes[role] = routes[role].filter(entry => entry.model !== key);
      if (!routes[role].length) delete routes[role];
    }
  };
  prune(next.routes);
  next.paused = (next.paused ?? []).filter(pair => pair.model !== key);
  if (!next.paused.length) delete next.paused;
  Object.values(next.projects).forEach(policy => prune(policy.routes));
  return next;
}

export function addRoute(config, project, role, entry) {
  const next = copy(config);
  const routes = scoped(next, project);
  routes[role] = [...(routes[role] ?? []), entry];
  return next;
}

export function moveRoute(config, project, role, index, step) {
  const next = copy(config);
  const list = scoped(next, project)[role];
  const to = index + step;
  if (!list || to < 0 || to >= list.length) return next;
  [list[index], list[to]] = [list[to], list[index]];
  return next;
}

export function removeRoute(config, project, role, index) {
  const next = copy(config);
  const routes = scoped(next, project);
  routes[role] = (routes[role] ?? []).filter((_, at) => at !== index);
  if (!routes[role].length) delete routes[role];
  return next;
}

export function setLocalOnly(config, project, on) {
  const next = copy(config);
  (next.projects[project] ??= { local_only: false, routes: {} }).local_only = on;
  return next;
}

// Which list a role uses for this project: its own when it has one.
export function effectiveRoutes(config, project, role) {
  const own = config.projects[project]?.routes?.[role] ?? [];
  return own.length ? { scope: "project", entries: own } : { scope: "default", entries: config.routes[role] ?? [] };
}

export function routeText(entry, models, runners) {
  const model = models.find(({ key }) => key === entry.model);
  const runner = runners.find(({ id }) => id === entry.runner)?.name ?? entry.runner;
  return model ? `${runner} with ${model.model} (${whereText(model)})` : `${runner} with a removed model`;
}

function modelsCard(routes, save) {
  const { config, servers } = routes;
  const submit = event => {
    event.preventDefault();
    const form = event.target.elements;
    save(withModel(config, {
      key: form.key.value.trim(), model: form.model.value.trim(), ...hostChoice(form.host.value, form.url.value),
      tools: form.tools.checked, context: Number(form.context.value),
    }), "routes-model");
  };
  return h("section", { class: "card stack", "aria-labelledby": "models-title" },
    h("h2", { id: "models-title" }, "Models"),
    servers.map(server => h("p", { class: "small muted" }, serverText(server))),
    config.models.length
      ? h("div", { class: "scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Name", "Model ID", "Runs", "Tools", "Context", ""].map(name => h("th", { scope: "col" }, name)))),
        h("tbody", {}, config.models.map(model => h("tr", {},
          h("th", { scope: "row" }, model.key), h("td", {}, model.model),
          h("td", {}, model.host === "local" ? `On this computer, through ${whereText(model)}${model.url ? ` at ${model.url}` : ""}` : "Hosted"),
          h("td", {}, model.tools ? "Yes" : "No"), h("td", {}, model.context.toLocaleString()),
          h("td", {}, h("button", { class: "button", type: "button", "aria-label": `Remove model ${model.key}`,
            onclick: () => save(withoutModel(config, model.key)) }, "Remove")))))))
      : h("p", { class: "muted" }, "No models yet. Add the ones your runners can use."),
    h("form", { class: "form", "data-key": "routes-model", onsubmit: submit, "aria-label": "Add a model" },
      h("h3", {}, "Add a model"),
      field("Short name", h("input", { name: "key", required: true, maxlength: 40, pattern: "[a-z0-9][a-z0-9_\\-]*" }), "Lowercase letters, digits, - or _. Routes refer to it."),
      field("Model ID", h("input", { name: "model", required: true, maxlength: 200 }), "As the runner, Ollama or Unsloth names it. Credentials stay with the runner."),
      field("Runs", h("select", { name: "host" }, h("option", { value: "hosted" }, "Hosted"),
        h("option", { value: "local" }, "On this computer, through Ollama"), h("option", { value: "unsloth" }, "On this computer, through Unsloth"))),
      field("Local address", h("input", { name: "url", type: "url", maxlength: 200, placeholder: "http://127.0.0.1:8888" }),
        "Optional, for a local model. Leave it empty to use the server's usual address. Only Codex can use a model served by Unsloth."),
      field("Context in tokens", h("input", { name: "context", type: "number", min: 1, max: 10000000, step: 1, required: true, value: 128000 })),
      h("label", { class: "choice" }, h("input", { name: "tools", type: "checkbox", checked: true }), "Supports tool calling"),
      h("button", { class: "primary" }, "Add model")));
}

function routeList(routes, runners, save, project, role, scope) {
  const { config } = routes;
  const owner = scope === "project" ? project : "";
  const list = (owner ? config.projects[project]?.routes : config.routes)?.[role] ?? [];
  const where = scope === "project" ? "this project" : "every project";
  if (!list.length) return h("p", { class: "small muted" }, `No routes for ${where}.`);
  return h("ol", { class: "stack" }, list.map((entry, index) => {
    const text = routeText(entry, config.models, runners);
    const paused = (config.paused ?? []).some(pair => pair.runner === entry.runner && pair.model === entry.model);
    return h("li", {}, h("span", {}, text), paused && h("span", { class: "pill wait" }, "Paused"), " ",
      h("span", { class: "row" },
        h("button", { class: "button", type: "button", disabled: index === 0, "aria-label": `Move up: ${text}, ${where}`,
          onclick: () => save(moveRoute(config, owner, role, index, -1)) }, "Up"),
        h("button", { class: "button", type: "button", disabled: index === list.length - 1, "aria-label": `Move down: ${text}, ${where}`,
          onclick: () => save(moveRoute(config, owner, role, index, 1)) }, "Down"),
        h("button", { class: "button", type: "button", "aria-label": `Remove route: ${text}, ${where}`,
          onclick: () => save(removeRoute(config, owner, role, index)) }, "Remove")));
  }));
}

function routesCard(routes, { runners, project }, save) {
  const { config, roles } = routes;
  const policy = config.projects[project.id] ?? { local_only: false, routes: {} };
  const submit = event => {
    event.preventDefault();
    const form = event.target.elements;
    const owner = form.scope.value === "project" ? project.id : "";
    save(addRoute(config, owner, form.role.value, { runner: form.runner.value, model: form.model.value }), "routes-add");
  };
  return h("section", { class: "card stack", "aria-labelledby": "routes-title" },
    h("h2", { id: "routes-title" }, "Routes"),
    h("p", { class: "small muted" }, "Choose Routes under Run with on the board, and each attempt takes the first route that can run: allowed by this project's policy, with its runner installed and a model that has the tools and context the role needs. Routes it passes over are recorded on the attempt. Only Implementation runs today."),
    h("label", { class: "choice" }, h("input", { type: "checkbox", checked: policy.local_only,
      onchange: event => save(setLocalOnly(config, project.id, event.target.checked)) }),
    "Keep this project's work on this computer. Hosted routes are skipped, and a task with no local route waits until one can run."),
    roles.map(role => {
      const { scope } = effectiveRoutes(config, project.id, role.id);
      return h("div", { class: "stack" },
        h("h3", {}, role.name, " ", h("span", { class: "small muted" }, role.tools ? `Needs tool calling and ${role.context.toLocaleString()} tokens` : `Needs ${role.context.toLocaleString()} tokens`)),
        h("p", { class: "small" }, scope === "project" ? "This project uses its own routes:" : "This project uses the routes for every project:"),
        routeList(routes, runners, save, project.id, role.id, "project"),
        h("p", { class: "small" }, "Every project:"),
        routeList(routes, runners, save, project.id, role.id, "default"));
    }),
    h("form", { class: "form", "data-key": "routes-add", onsubmit: submit, "aria-label": "Add a route" },
      h("h3", {}, "Add a route"),
      field("Applies to", h("select", { name: "scope" }, h("option", { value: "default" }, "Every project"), h("option", { value: "project" }, `This project (${project.name})`))),
      field("Role", h("select", { name: "role" }, roles.map(role => h("option", { value: role.id }, role.name)))),
      field("Runner", h("select", { name: "runner" }, runners.map(runner => h("option", { value: runner.id }, runner.name)))),
      field("Model", h("select", { name: "model", required: true, disabled: !config.models.length },
        config.models.map(model => h("option", { value: model.key }, `${model.key} · ${model.model}`)))),
      h("button", { class: "primary", disabled: !config.models.length }, "Add route")));
}

export function routesCards(context) {
  const { routes, saveRoutes } = context;
  if (!routes) return h("p", { class: "note" }, "Loading routes.");
  return h("div", { class: "columns" }, modelsCard(routes, saveRoutes), routesCard(routes, context, saveRoutes));
}
