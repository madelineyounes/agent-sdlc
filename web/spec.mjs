import { coordinatorRequest, saveDraft } from "./api.mjs";
import { brainstormContent } from "./brainstorm.mjs";
import { field, h } from "./dom.mjs";
import { emptyState } from "./shell.mjs";
import { sourceItem } from "./sources.mjs";

const criterion = /^\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)?(?:\[[ xX]\]\s+)?(?:AC-(\d{1,9})\b:?)?\s*/;

// Split acceptance criteria into rows, the way the coordinator numbers them.
export function criteriaRows(text = "") {
  return text.split(/\r?\n/).filter(line => line.trim() && !line.trim().startsWith("#")).map(line => {
    const match = line.match(criterion);
    return { key: match[1] ? `AC-${match[1]}` : "", text: line.slice(match[0].length).trim() };
  }).filter(row => row.text);
}

// Mark what a draft adds or rewords compared with the approved revision.
export function compareCriteria(latest, approved) {
  const before = new Map(criteriaRows(approved?.criteria).map(row => [row.key, row.text]));
  const draft = approved && latest && latest.number !== approved.number;
  return criteriaRows(latest?.criteria).map(row => ({
    ...row,
    change: !draft ? "" : !before.has(row.key) ? "added" : before.get(row.key) === row.text ? "" : "changed",
  }));
}

async function send(context, body, finished) {
  try {
    const sendDraft = body.action === "save" ? saveDraft : coordinatorRequest;
    context.spec = await sendDraft("/api/spec", body);
    if (body.action === "save") context.local.fromNotes = null;
    await context.reload();
    context.say("Saved");
    context.paint(finished);
  } catch (failure) {
    context.fail(failure);
  }
}

// Notes carried over from Brainstorm wait in the form until the builder saves them.
function withNotes(criteria, notes) {
  const known = new Set(criteriaRows(criteria).map(({ text }) => text));
  return [criteria, ...notes.filter(note => !known.has(note))].filter(Boolean).join("\n");
}

function draftForm(context, latest) {
  const notes = context.local.fromNotes ?? [];
  return h("form", { class: "form", id: "spec-draft", "data-key": "spec-draft", "aria-labelledby": "draft-title",
    oninput: event => {
      // A changed draft has to be saved before it can be approved.
      if (event.isTrusted) for (const part of document.querySelectorAll("[data-approve]")) part.hidden = true;
    },
    onsubmit: event => {
      event.preventDefault();
      const { journey, criteria } = event.target.elements;
      send(context, {
        action: "save", project: context.project, revision: latest?.number ?? null,
        journey: journey.value, criteria: criteria.value, sources: brainstormContent(context).sources,
      }, "spec-draft");
    } },
  h("h2", { id: "draft-title" }, latest ? "Edit the draft" : "Write the first draft"),
  notes.length > 0 && h("p", { class: "note pink", role: "status" }, `${notes.length} ${notes.length === 1 ? "note" : "notes"} from Brainstorm ${notes.length === 1 ? "is" : "are"} added to the criteria below. Reword them, then save the draft. `,
    h("button", { class: "link", type: "button", onclick: () => { context.local.fromNotes = null; context.paint("spec-draft"); } }, "Leave them out")),
  field("User journey", h("textarea", { name: "journey", rows: 5, maxlength: 20000 }, latest?.journey ?? ""), "Who uses it, and what they do from start to finish."),
  field("Acceptance criteria", h("textarea", { name: "criteria", rows: 6, maxlength: 20000 }, withNotes(latest?.criteria ?? "", notes)),
    "One per line. Saving numbers each one, such as AC-3. Keep the number when you reword a criterion."),
  h("p", { class: "small muted" }, "Saving also copies the references from Research into this revision."),
  h("button", { class: "primary" }, "Save draft"));
}

function criteriaList(latest, approved) {
  const rows = compareCriteria(latest, approved);
  if (!rows.length) return h("p", { class: "muted" }, "No acceptance criteria yet.");
  return h("ol", { class: "plain criteria" }, rows.map(row => h("li", { "data-change": row.change || null },
    h("span", { class: "key" }, row.key || "New"),
    h("span", {}, row.change && h("span", { class: "pill" }, row.change === "added" ? `Added in r${latest.number}` : `Changed in r${latest.number}`),
      row.change && " ", row.text))));
}

function approvalCard(context, state) {
  const { latest } = state;
  const ready = latest?.journey && latest.criteria && latest.rationale === null && !context.local.fromNotes?.length;
  if (!ready) return null;
  return h("section", { class: "card dashed", "data-approve": "", "aria-labelledby": "approve-title" },
    h("p", { class: "small muted" }, "Before you approve"),
    h("h2", { id: "approve-title" }, state.carries.length
      ? `r${latest.number} carries ${state.carries.length} ${state.carries.length === 1 ? "task" : "tasks"}`
      : `Approve revision ${latest.number}`),
    state.carries.length > 0 && h("ul", { class: "plain stack" }, state.carries.map(([title, changed]) => h("li", { class: "carried" },
      h("strong", {}, title), h("br"), h("span", { class: "small muted" }, changed ? "Its criteria changed, so it needs your review." : "Moves to this revision unchanged.")))),
    h("form", { class: "form", id: "approve", "data-key": "approve", onsubmit: event => {
      event.preventDefault();
      send(context, { action: "approve", project: context.project.id, revision: latest.number, rationale: event.target.elements.rationale.value }, "approve");
    } },
    field("Why approve it?", h("textarea", { name: "rationale", rows: 3, maxlength: 4000, required: true }), "Required. Learn quotes it later."),
    h("button", { class: "primary" }, `Approve revision ${latest.number}`)));
}

function revisions(state) {
  const rows = [state.latest, state.approved].filter((revision, index, all) => revision && all.findIndex(other => other?.number === revision.number) === index);
  return h("section", { class: "card", "aria-labelledby": "revisions-title" }, h("h2", { id: "revisions-title" }, "Revisions"),
    h("ul", { class: "plain stack" }, rows.map(revision => h("li", { class: "row spread" },
      h("strong", {}, `r${revision.number} · ${revision.rationale === null ? "draft" : "approved"}`),
      revision.rationale && h("span", { class: "small muted" }, `Because: ${revision.rationale}`)))));
}

export function specView(context) {
  const { spec: state, project } = context;
  const { latest, approved } = state ?? {};
  const title = "Specs";
  const sources = brainstormContent(context).sources;
  const kicker = latest && h("p", { class: "row" },
    h("span", { class: latest.rationale === null ? "pill wait" : "pill pass" }, `r${latest.number} ${latest.rationale === null ? "draft" : "approved"}`),
    approved && approved.number !== latest.number && h("span", { class: "pill" }, `Based on r${approved.number}, approved`));
  const tabs = h("nav", { class: "tabs", "aria-label": "Spec views" },
    h("a", { href: "#specs", "aria-current": "page" }, "Spec"), h("a", { href: "#ui" }, `UI · ${latest?.frames.length ?? 0} frames`));
  if (!latest) {
    return { title, heading: `${project.name} spec`, lead: "No saved spec yet.", body: [tabs,
      emptyState("Nothing woven yet", "Write the user journey and acceptance criteria. Agents start only from an approved revision."),
      h("div", { class: "card" }, draftForm(context, null))] };
  }
  const shownSources = latest.sources;
  return {
    title, heading: `${project.name} spec`, kicker,
    note: `Revision ${latest.number} · ${latest.rationale === null ? "draft" : "approved"}`,
    body: [tabs, h("div", { class: "spec-layout" },
      h("div", { class: "card stack" },
        h("h2", {}, "User journey"), h("p", { class: "prose" }, latest.journey || "No journey yet."),
        h("h2", {}, "Acceptance criteria"), criteriaList(latest, approved),
        h("h2", {}, "Supporting documents"),
        h("div", { class: "documents" },
          h("a", { class: "card pick", href: "#research" }, h("strong", {}, "Research"), h("span", { class: "small muted" }, `${shownSources.length} in this revision · ${sources.length} in Research`)),
          h("a", { class: "card pick", href: "#brainstorm" }, h("strong", {}, "Brainstorm board"), h("span", { class: "small muted" }, `${context.sketch?.content.nodes.length ?? 0} items`)),
          h("a", { class: "card pick", href: "#ui" }, h("strong", {}, "UI specs"), h("span", { class: "small muted" }, `${latest.frames.length} frames${latest.theme ? " and a theme" : ""}`))),
        shownSources.length > 0 && h("ul", {}, shownSources.map(source => sourceItem(source, id => `#library/${id}`))),
        h("details", { "data-key": "edit-draft", open: latest.rationale === null || context.local.fromNotes?.length > 0 || null }, h("summary", {}, latest.rationale === null ? "Edit the draft" : "Start a new revision"),
          draftForm(context, latest))),
      h("div", { class: "stack" },
        approvalCard(context, state),
        latest.rationale !== null && h("section", { class: "card" }, h("h2", {}, `Revision ${latest.number} is approved`),
          h("p", {}, `Because: ${latest.rationale}`), h("a", { class: "button", href: "#roadmap" }, "Open the roadmap")),
        revisions(state)))],
  };
}
