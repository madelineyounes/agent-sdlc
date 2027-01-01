import { saveProject } from "./projects.mjs";
import { brainstormContent, saveBrainstorm } from "./brainstorm.mjs";
import { field, h, webLink } from "./dom.mjs";
import { emptyState } from "./shell.mjs";
import { siteName, topicGroups, usedIn } from "./sources.mjs";

const filters = { "": ["All", () => true], yours: ["Yours", ({ origin }) => origin !== "ai"], ai: ["AI suggestions", ({ origin }) => origin === "ai"] };

async function change(context, sources, finished = "") {
  try {
    await saveBrainstorm(context, { sources }, finished);
    return true;
  } catch (failure) {
    context.fail(failure);
    return false;
  }
}

function edit(context, index) {
  context.local.editing = index;
  context.paint();
  document.querySelector("#reference-title")?.focus();
}

function row(context, { source, index }) {
  const { sources } = brainstormContent(context);
  const places = usedIn(source, context);
  const without = sources.filter((_, other) => other !== index);
  const ai = source.origin === "ai";
  const action = (text, label, work) => h("button", { class: "link", type: "button", "aria-label": `${label}: ${source.title}`, onclick: work }, text);
  return h("tr", { "data-ai": ai || null },
    h("th", { scope: "row" }, source.url ? webLink(source.url, source.title) : h("span", {}, source.title), h("br"),
      h("span", { class: "small muted" }, source.library ? "From your Library" : siteName(source.url) || "Note · no link")),
    h("td", {}, source.claim || h("span", { class: "muted" }, "No claim yet")),
    h("td", {}, places.length ? places.map(({ href, label }) => h("a", { href }, label)).reduce((all, link) => [...all, all.length ? ", " : "", link], [])
      : h("span", { class: "muted" }, "Not used yet")),
    h("td", {}, h("span", { class: ai ? "pill suggestion" : "pill" }, ai ? "AI suggestion" : "You"),
      h("span", { class: "row small" },
        ai && action("Keep", "Keep", () => change(context, sources.map((item, other) => other === index ? { ...item, origin: "builder" } : item))),
        action("Edit", "Edit", () => edit(context, index)),
        action(ai ? "Dismiss" : "Remove", ai ? "Dismiss" : "Remove", () => change(context, without)))));
}

function referenceForm(context) {
  const { sources } = brainstormContent(context);
  const index = context.local.editing;
  const current = sources[index] ?? { title: "", url: "", topic: "", claim: "", origin: "builder", library: "" };
  const key = `reference-${index ?? "new"}`;
  const topics = [...new Set(sources.map(({ topic }) => topic).filter(Boolean))];
  const input = (name, props = {}) => h("input", { name, value: current[name], ...props });
  const library = h("select", { class: "inline", disabled: !context.library.length, onchange: async event => {
    const item = context.library.find(({ id }) => id === event.target.value);
    event.target.value = "";
    if (item) await change(context, [...sources, { title: item.title, url: item.url, topic: "", claim: item.detail.slice(0, 240), origin: "builder", library: item.id }]);
  } }, h("option", { value: "" }, context.library.length ? "Insert from Library" : "Library is empty"),
  context.library.map(item => h("option", { value: item.id }, item.title)));
  return h("form", { class: "card form", id: "reference", "data-key": key, "aria-labelledby": "reference-heading", onsubmit: async event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target));
    const source = { ...current, ...values };
    const next = index === undefined ? [...sources, source] : sources.map((item, other) => other === index ? source : item);
    if (await change(context, next, key)) {
      context.local.editing = undefined;
      context.paint(key);
    }
  } },
  h("h2", { id: "reference-heading" }, index === undefined ? "Add a reference" : `Edit ${current.title}`),
  h("div", { class: "columns" },
    field("Title", input("title", { id: "reference-title", maxlength: 120, required: true })),
    field("URL", input("url", { type: "url" }), current.library ? "Optional for a Library item." : "A web address. Required unless it comes from your Library."),
    field("Topic", input("topic", { maxlength: 80, list: "reference-topics" }), "References with the same topic are grouped."),
    field("Added by", h("select", { name: "origin" },
      h("option", { value: "builder", selected: current.origin !== "ai" }, "You"),
      h("option", { value: "ai", selected: current.origin === "ai" }, "AI suggestion")))),
  h("datalist", { id: "reference-topics" }, topics.map(topic => h("option", { value: topic }))),
  field("Claim or decision it supports", h("textarea", { name: "claim", rows: 2, maxlength: 240 }, current.claim)),
  h("div", { class: "row" }, h("button", { class: "primary" }, index === undefined ? "Add reference" : "Save reference"),
    index !== undefined && h("button", { class: "button", type: "button", onclick: () => { context.local.editing = undefined; context.paint(key); } }, "Cancel"),
    index === undefined && h("label", { class: "row small" }, "Or insert from your Library", library)));
}

export function researchView(context) {
  const { sources } = brainstormContent(context);
  const [, part = ""] = context.route;
  const filter = part in filters ? part : "";
  const shown = sources.filter(filters[filter][1]);
  const groups = topicGroups(sources).map(group => ({ ...group, rows: group.rows.filter(({ source }) => filters[filter][1](source)) }))
    .filter(({ rows }) => rows.length);
  const suggestions = sources.filter(({ origin }) => origin === "ai").length;
  const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
  return {
    title: "Research",
    lead: `${plural(groups.length, "topic")} · ${plural(sources.length, "reference")} · ${plural(suggestions, "AI suggestion")} to review`,
    actions: [h("button", { class: "primary", type: "button", onclick: () => edit(context, undefined) }, "Add reference")],
    body: [
      h("form", { class: "card stack", onsubmit: async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const topic = form.elements.topic.value.trim();
        form.querySelector("button").disabled = true;
        try {
          const result = await saveProject({ action: "suggest_sources", project: context.project.id, topic });
          const next = [...brainstormContent(context).sources];
          for (const item of result.sources) {
            if (!next.some(source => source.url === item.url)) next.push(item);
          }
          if (next.length === brainstormContent(context).sources.length) context.say("No new sources found");
          else if (await change(context, next)) location.hash = '#research/ai';
        } catch (failure) {
          context.fail(failure);
        } finally {
          form.querySelector("button").disabled = false;
        }
      } },
      field("What should the sources cover?", h("input", { name: "topic", required: true, maxlength: 240 })),
      h("p", { class: "muted" }, "Only this topic goes to the configured OpenAI service. Check each link and claim before keeping it."),
      h("button", { class: "button" }, "Ask AI for sources")),
      h("nav", { class: "segments", "aria-label": "Show references" }, Object.entries(filters).map(([key, [text]]) =>
        h("a", { href: key ? `#research/${key}` : "#research", "aria-current": key === filter && "page" }, text))),
      shown.length ? groups.map(({ topic, rows }) => h("section", { class: "stack", "aria-label": topic || "No topic" },
        h("h2", { class: "topic" }, topic || "No topic"),
        h("div", { class: "card table-card scroll" }, h("table", {},
          h("thead", {}, h("tr", {}, ["Reference", "Claim it supports", "Used in", "Added by"].map(name => h("th", { scope: "col" }, name)))),
          h("tbody", {}, rows.map(item => row(context, item)))))))
        : emptyState(sources.length ? "Nothing matches" : "No references yet",
          sources.length ? "No reference matches this filter." : "Add links that back a claim or a decision. The spec carries them when you save it."),
      referenceForm(context),
    ],
  };
}
