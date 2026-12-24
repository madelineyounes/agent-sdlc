import { coordinatorRequest } from "./api.mjs";
import { field, h, webLink } from "./dom.mjs";
import { emptyState } from "./shell.mjs";

export const kinds = {
  tool: "Tool", library: "Code library", api: "API", pattern: "Pattern",
  check: "Check template", prompt: "Agent prompt", reference: "Reference", component: "UI component", theme: "App theme",
};
const savers = { "": "Anyone", builder: "You", arachne: "Arachne" };

// Keep the items that match the chosen kind, who saved them, and every search word.
export function filterLibrary(items, { kind = "", by = "", search = "" } = {}) {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return items.filter(item => (!kind || item.kind === kind) && (!by || (item.added_by === "arachne") === (by === "arachne"))
    && words.every(word => `${item.title} ${item.detail} ${item.url}`.toLowerCase().includes(word)));
}

async function send(context, body, finished = "") {
  if (context.libraryBusy) return false;
  context.libraryBusy = true;
  try {
    const { items, proposals, projects, brainstorm } = await coordinatorRequest("/api/library", body);
    Object.assign(context, { library: items, proposals, libraryProjects: projects });
    if (body.action === "use" && body.project === context.project.id) context.brainstorm = brainstorm;
    if (body.action === "try") await context.reload().catch(() => {});
    context.say(({ look: "Looked through approved work", try: "Trial requested", use: "Linked to project" })[body.action] ?? "Saved");
    context.paint(finished);
    return true;
  } catch (failure) {
    context.fail(failure);
    return false;
  } finally {
    context.libraryBusy = false;
  }
}

function card(item, { actions = [], forms = [] } = {}) {
  const by = item.id ? ` · saved by ${item.added_by === "arachne" ? "Arachne with your approval" : "you"}`
    : ` · proposed by ${item.added_by === "arachne" ? "Arachne" : "you"}`;
  return h("article", { class: "card stack", id: item.id || null, tabindex: item.id ? -1 : null },
    h("p", { class: "small muted" }, kinds[item.kind] + by),
    h("h3", {}, item.url ? webLink(item.url, item.title) : item.title),
    item.detail && (item.kind === "theme" ? h("p", {}, "Saved app theme. Use it in any project's UI specs.")
      : item.kind === "check" ? h("code", {}, item.detail) : item.kind === "component" ? h("pre", {}, item.detail) : h("p", {}, item.detail)),
    item.reason && h("p", { class: "small muted" }, item.reason),
    item.projects.length > 0 && h("p", { class: "small muted" }, `Used in ${item.projects.join(", ")}`),
    item.discussion?.length > 0 && h("ol", { class: "plain stack", "aria-label": `Discussion: ${item.title}` },
      item.discussion.map(message => h("li", { class: message.author === "arachne" ? "note pink" : "note" },
        h("strong", {}, message.author === "arachne" ? "Arachne" : "You"), h("p", {}, message.text)))),
    actions.length > 0 && h("div", { class: "row" }, actions),
    forms.length > 0 && h("div", { class: "stack" }, forms));
}

function proposeForm(context) {
  const options = selected => Object.entries(kinds).filter(([value]) => value !== "theme").map(([value, text]) => h("option", { value, selected: value === selected }, text));
  return h("form", { class: "card form", id: "library-add", "data-key": "library-add", "aria-labelledby": "library-add-title", onsubmit: event => {
    event.preventDefault();
    send(context, { action: "propose", item: Object.fromEntries(new FormData(event.target)) }, "library-add");
  } },
  h("h3", { id: "library-add-title" }, "Add something you found"),
  h("div", { class: "columns" },
    field("Title", h("input", { name: "title", maxlength: 120, required: true })),
    field("Kind", h("select", { name: "kind" }, options("tool"))),
    field("URL (optional)", h("input", { name: "url", type: "url" }))),
  field("What it is for", h("textarea", { name: "detail", rows: 2, maxlength: 2000 }), "For a check template, enter its command. For a UI component, enter frame layout lines."),
  h("button", { class: "primary" }, "Propose"));
}

function replyForm(context, item) {
  const key = `library-reply-${item.origin}`;
  return h("form", { class: "form", "data-key": key, onsubmit: event => {
    event.preventDefault();
    send(context, { action: "reply", origin: item.origin, text: new FormData(event.target).get("text") }, key);
  } }, field("Reply to Arachne", h("textarea", { name: "text", required: true, maxlength: 2000, rows: 2,
    "aria-label": `Reply to Arachne: ${item.title}` })), h("button", { class: "button", "aria-label": `Send reply: ${item.title}` }, "Reply"));
}

function trialForm(context, item) {
  const key = `library-trial-${item.origin}`;
  const tasks = context.libraryProjects.flatMap(project => project.tasks.map(task => ({ project, task })));
  const runner = context.runner === "route" ? "Routes" : context.runners.find(runner => runner.id === context.runner)?.name;
  return h("form", { class: "form", "data-key": key, onsubmit: event => {
    event.preventDefault();
    const [project, revision, task] = JSON.parse(new FormData(event.target).get("task"));
    send(context, { action: "try", origin: item.origin, project, revision, task, runner: context.runner }, key);
  } }, field("Trial task", h("select", { name: "task", required: true, disabled: !tasks.length, "aria-label": `Trial task: ${item.title}` },
    h("option", { value: "" }, tasks.length ? "Choose a task" : "No eligible tasks"),
    tasks.map(({ project, task }) => h("option", { value: JSON.stringify([project.id, project.revision, task.id]) }, `${project.name} · ${task.title}`))),
    runner ? `Run with ${runner} and try this resource without saving it to the Library.` : "Choose a runner on the Roadmap first."),
    h("button", { class: "button", disabled: !tasks.length || !context.runner, "aria-label": `Try it on one task: ${item.title}` }, "Try it on one task"));
}

function proposalCard(context, item) {
  const needsReply = item.added_by === "builder" && !item.discussion?.some(message => message.author === "builder");
  return card(item, {
    actions: [h("button", { class: "primary", type: "button", disabled: needsReply, "aria-label": `Save to Library: ${item.title}`, onclick: () => send(context, { action: "save", origin: item.origin }) }, "Save to Library"),
      h("button", { class: "button", type: "button", "aria-label": `Not now: ${item.title}`, onclick: () => send(context, { action: "decline", origin: item.origin }) }, "Not now")],
    forms: [needsReply && h("p", { class: "small muted" }, "Reply before saving your proposal."), replyForm(context, item), trialForm(context, item)],
  });
}

function useForm(context, item) {
  const key = `library-use-${item.id}`;
  return h("form", { class: "form", "data-key": key, onsubmit: event => {
    event.preventDefault();
    send(context, { action: "use", id: item.id, project: new FormData(event.target).get("project") }, key);
  } }, field("Project", h("select", { name: "project", required: true, "aria-label": `Use in project: ${item.title}` },
    h("option", { value: "" }, "Choose a project"),
    context.libraryProjects.map(project => h("option", { value: project.id }, project.name)))),
    h("button", { class: "button", "aria-label": `Use in a project: ${item.title}` }, "Use in a project"));
}

function collections(context) {
  const { library: items, local } = context;
  const pick = (kind, text, count) => h("li", {}, h("button", { class: "collection", type: "button", "aria-pressed": String((local.libraryKind ?? "") === kind),
    onclick: () => { local.libraryKind = kind; context.paint(); } }, h("span", {}, text), h("span", {}, count)));
  return h("section", { class: "card", "aria-labelledby": "collections-title" }, h("h2", { id: "collections-title" }, "Collections"),
    h("ul", { class: "plain" }, pick("", "Everything", items.length),
      Object.entries(kinds).map(([kind, text]) => [kind, text, items.filter(item => item.kind === kind).length])
        .filter(([, , count]) => count).map(([kind, text, count]) => pick(kind, text, count))));
}

export function libraryView(context) {
  const { library: items, proposals, local } = context;
  const filters = { kind: local.libraryKind ?? "", by: local.libraryBy ?? "", search: local.librarySearch ?? "" };
  const shown = filterLibrary(items, filters);
  return {
    title: "Library",
    lead: "Tools, libraries and patterns you and Arachne find worth keeping. Use them in any project from Research or Brainstorm.",
    actions: [h("button", { class: "button", type: "button", onclick: () => send(context, { action: "look" }) }, "Ask Arachne to look"),
      h("button", { class: "primary", type: "button", onclick: () => document.querySelector("#library-add [name=title]")?.focus() }, "Propose a resource")],
    body: [h("div", { class: "spec-layout" },
      h("div", { class: "stack" },
        h("div", { class: "row spread" }, h("h2", {}, `Proposals · ${proposals.length} open`), h("span", { class: "small muted" }, "Nothing is saved until you choose it")),
        proposeForm(context),
        proposals.map(item => proposalCard(context, item)),
        proposals.length === 0 && h("p", { class: "muted" }, "Arachne proposes things from work you approved. None are waiting.")),
      h("div", { class: "stack" }, collections(context),
        h("aside", { class: "note" }, h("strong", {}, "How it works"),
          h("p", { class: "small" }, "Propose something and discuss what you would use it for. Arachne looks through approved work for reusable resources, with evidence for each one. Save only what you agree to keep.")))),
    h("section", { class: "stack", "aria-labelledby": "saved-title" },
      h("div", { class: "row spread" }, h("h2", { id: "saved-title" }, `Saved · ${items.length}`),
        h("div", { class: "segments", role: "group", "aria-label": "Saved by" }, Object.entries(savers).map(([by, text]) =>
          h("button", { type: "button", "aria-pressed": String(filters.by === by), onclick: () => { local.libraryBy = by; context.paint(); } }, text)))),
      field("Search the Library", h("input", { id: "library-search", type: "search", value: filters.search,
        oninput: event => { if (event.isTrusted) { local.librarySearch = event.target.value; context.paint(); } } })),
      h("p", { class: "small muted", role: "status" }, items.length ? `Showing ${shown.length} of ${items.length}` : ""),
      items.length ? h("div", { class: "library-grid" }, shown.map(item => card(item, { forms: [useForm(context, item)] })))
        : emptyState("Nothing saved yet", "Add a tool, pattern, or check above, or save one Arachne proposes."))],
  };
}
