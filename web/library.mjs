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
  try {
    const { items, proposals } = await coordinatorRequest("/api/library", body);
    Object.assign(context, { library: items, proposals });
    context.say("Saved");
    context.paint(finished);
    return true;
  } catch (failure) {
    context.fail(failure);
    return false;
  }
}

function card(item, ...actions) {
  const by = item.id ? ` · saved by ${item.added_by === "arachne" ? "Arachne with your approval" : "you"}` : "";
  return h("article", { class: "card stack", id: item.id || null, tabindex: item.id ? -1 : null },
    h("p", { class: "small muted" }, kinds[item.kind] + by),
    h("h3", {}, item.url ? webLink(item.url, item.title) : item.title),
    item.detail && (item.kind === "theme" ? h("p", {}, "Saved app theme. Use it in any project's UI specs.")
      : item.kind === "check" ? h("code", {}, item.detail) : item.kind === "component" ? h("pre", {}, item.detail) : h("p", {}, item.detail)),
    item.reason && h("p", { class: "small muted" }, item.reason),
    item.projects.length > 0 && h("p", { class: "small muted" }, `Used in ${item.projects.join(", ")}`),
    actions.length > 0 && h("div", { class: "row" }, actions));
}

function proposeForm(context) {
  const options = selected => Object.entries(kinds).filter(([value]) => value !== "theme").map(([value, text]) => h("option", { value, selected: value === selected }, text));
  return h("form", { class: "card form", id: "library-add", "data-key": "library-add", "aria-labelledby": "library-add-title", onsubmit: event => {
    event.preventDefault();
    send(context, { action: "add", item: Object.fromEntries(new FormData(event.target)) }, "library-add");
  } },
  h("h3", { id: "library-add-title" }, "Add something you found"),
  h("div", { class: "columns" },
    field("Title", h("input", { name: "title", maxlength: 120, required: true })),
    field("Kind", h("select", { name: "kind" }, options("tool"))),
    field("URL (optional)", h("input", { name: "url", type: "url" }))),
  field("What it is for", h("textarea", { name: "detail", rows: 2, maxlength: 2000 }), "For a check template, enter its command. For a UI component, enter frame layout lines."),
  h("button", { class: "primary" }, "Save to Library"));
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
    body: [h("div", { class: "spec-layout" },
      h("div", { class: "stack" },
        h("div", { class: "row spread" }, h("h2", {}, `Proposals · ${proposals.length} open`), h("span", { class: "small muted" }, "Nothing is saved until you choose it")),
        proposeForm(context),
        proposals.map(item => card(item,
          h("button", { class: "primary", type: "button", "aria-label": `Save to Library: ${item.title}`, onclick: () => send(context, { action: "save", origin: item.origin }) }, "Save to Library"),
          h("button", { class: "button", type: "button", "aria-label": `Not now: ${item.title}`, onclick: () => send(context, { action: "decline", origin: item.origin }) }, "Not now"))),
        proposals.length === 0 && h("p", { class: "muted" }, "Arachne proposes things from work you approved. None are waiting.")),
      h("div", { class: "stack" }, collections(context),
        h("aside", { class: "note" }, h("strong", {}, "How it works"),
          h("p", { class: "small" }, "You can add anything. Arachne proposes only what it can point to, like a check a task used, and it is saved only when you agree.")))),
    h("section", { class: "stack", "aria-labelledby": "saved-title" },
      h("div", { class: "row spread" }, h("h2", { id: "saved-title" }, `Saved · ${items.length}`),
        h("div", { class: "segments", role: "group", "aria-label": "Saved by" }, Object.entries(savers).map(([by, text]) =>
          h("button", { type: "button", "aria-pressed": String(filters.by === by), onclick: () => { local.libraryBy = by; context.paint(); } }, text)))),
      field("Search the Library", h("input", { id: "library-search", type: "search", value: filters.search,
        oninput: event => { if (event.isTrusted) { local.librarySearch = event.target.value; context.paint(); } } })),
      h("p", { class: "small muted", role: "status" }, items.length ? `Showing ${shown.length} of ${items.length}` : ""),
      items.length ? h("div", { class: "library-grid" }, shown.map(item => card(item)))
        : emptyState("Nothing saved yet", "Add a tool, pattern, or check above, or save one Arachne proposes."))],
  };
}
