import { coordinatorRequest } from "./api.mjs";
import { choice, field, h } from "./dom.mjs";
import { repoSlug } from "./format.mjs";
import { loadingState } from "./shell.mjs";

const WORKFLOW = ".github/workflows/checks.yml";
let state = {};

async function load(context, stack = state.stack ?? "") {
  state.loading = true;
  state.stack = stack;
  try {
    state.data = await coordinatorRequest(`/api/repository?${new URLSearchParams({ project: context.project.id, stack })}`);
  } catch (error) {
    context.fail(error);
  } finally {
    state.loading = false;
    context.paint();
  }
}

async function send(context, body, form = "") {
  try {
    const result = await coordinatorRequest("/api/repository", { project: context.project.id, ...body });
    if (result.owners) state.owners = result.owners;
    else state.data = result;
    if (result.repository) context.project.repository = result.repository;
    context.say("Saved");
    return true;
  } catch (error) {
    context.fail(error);
    await load(context);
    return false;
  } finally {
    context.paint(form);
  }
}

function planForm(context, data) {
  const { setup, proposals, existing } = data;
  const offers = proposals.length ? proposals : [];
  const kept = setup && setup.state !== "done" ? setup : null;
  const picked = offers.findIndex(offer => offer.source === kept?.source);
  const first = kept?.workflow ?? offers[0]?.workflow ?? "";
  const workflow = h("textarea", { name: "workflow", rows: 18, class: "code", spellcheck: "false", required: true }, first);
  const submit = async event => {
    event.preventDefault();
    const values = new FormData(event.target);
    const offer = offers[Number(values.get("source"))];
    const text = values.get("workflow");
    const source = offer ? `${offer.source}${offer.workflow.trim() === text.trim() ? "" : ", edited by you"}` : kept?.source ?? "Written by you";
    await send(context, {
      action: "save", id: kept?.id, source, workflow: text,
      owner: values.get("owner") ?? "", name: values.get("name") ?? "", private: values.get("visibility") !== "public",
    }, "repository-plan");
    document.querySelector("#repository-preview-title")?.focus();
  };
  return h("form", { class: "card form", "data-key": "repository-plan", "aria-labelledby": "repository-plan-title", onsubmit: submit },
    h("h2", { id: "repository-plan-title" }, existing ? `CI checks for ${existing}` : "New GitHub repository"),
    existing
      ? h("p", { class: "muted" }, "The workflow goes on its own branch with a draft pull request. Arachne never pushes it to the default branch.")
      : [
        h("div", { class: "row" },
          field("Owner", h("input", { name: "owner", required: true, maxlength: 39, list: "repository-owners", value: kept?.owner ?? state.owners?.[0] ?? "" }),
            "Your account, or an organization you can create repositories in."),
          h("datalist", { id: "repository-owners" }, (state.owners ?? []).map(owner => h("option", { value: owner }))),
          h("button", { class: "button", type: "button", onclick: () => send(context, { action: "owners" }) }, "Find my accounts")),
        field("Repository name", h("input", { name: "name", required: true, maxlength: 100, value: kept?.name ?? repoSlug(context.project.name) })),
        field("Visibility", h("select", { name: "visibility" },
          h("option", { value: "private", selected: kept ? kept.private : true }, "Private"),
          h("option", { value: "public", selected: kept ? !kept.private : false }, "Public"))),
      ],
    field("Stack for a starter workflow", h("select", { name: "stack", onchange: event => load(context, event.target.value) },
      [["", "Read it from the approved spec"], ["python", "Python"], ["node", "Node"], ["python,node", "Python and Node"]].map(([value, text]) =>
        h("option", { value, selected: value === (state.stack ?? "") }, text)))),
    offers.length
      ? h("fieldset", {}, h("legend", {}, "Where the checks come from"),
        offers.map((offer, index) => h("div", {},
          choice("radio", "source", String(index), `${offer.source}: ${offer.checks.map(check => check.command).join(", ")}`, index === Math.max(picked, 0)),
          h("p", { class: "small muted" }, offer.detail))))
      : h("p", { class: "muted" }, "Nothing to propose yet. Choose a stack, approve task checks, or save a check to the Library."),
    field("Workflow file", workflow, `${WORKFLOW}. Edit it before you approve. Actions stay pinned to commit SHAs.`),
    h("div", { class: "row" }, h("button", { class: "primary", disabled: !offers.length && !kept }, "Preview")));
}

function pickOffer(event, offers) {
  // Choosing where the checks come from replaces the workflow with that proposal.
  // Restoring typed text after a refresh sends input events, never change events.
  if (event.target.name !== "source") return;
  const form = event.target.closest("form");
  form.elements.workflow.value = offers[Number(event.target.value)].workflow;
}

function previewCard(context, data) {
  const { setup, preview } = data;
  const isNew = setup.kind === "new";
  const run = () => send(context, { action: "run", id: setup.id });
  const actions = {
    draft: h("button", { class: "primary", type: "button", onclick: async () => {
      if (await send(context, { action: "approve", id: setup.id })) await run();
    } }, isNew ? "Approve and create the repository" : "Approve and open the draft pull request"),
    approved: h("button", { class: "primary", type: "button", onclick: run }, isNew ? "Create the repository" : "Open the draft pull request"),
    pending: h("button", { class: "primary", type: "button", onclick: run }, "Try again"),
    blocked: h("button", { class: "primary", type: "button", onclick: run }, "Try again"),
  };
  return h("section", { class: "card stack", "aria-labelledby": "repository-preview-title" },
    h("h2", { id: "repository-preview-title", tabindex: -1 }, setup.state === "draft" ? "Before anything reaches GitHub" : "Approved"),
    h("p", {}, preview.summary),
    setup.note && h("p", { class: "alert-box", role: "status" }, setup.note),
    preview.files.map(file => h("div", {}, h("h3", {}, file.path), h("pre", {}, file.content))),
    h("p", { class: "small muted" }, `Proposed from ${setup.source}.`),
    h("div", { class: "row" }, actions[setup.state]));
}

function outcome(context, data) {
  const { setup, repository, checkout } = data;
  const name = data.existing.split("/")[1] ?? "";
  return h("section", { class: "card stack", "aria-labelledby": "repository-done-title" },
    h("h2", { id: "repository-done-title" }, setup?.state === "done" ? "On GitHub" : "Repository"),
    h("p", {}, h("a", { href: repository, target: "_blank", rel: "noreferrer" }, repository)),
    setup?.pull_url && h("p", {}, "Draft pull request: ", h("a", { href: setup.pull_url, target: "_blank", rel: "noreferrer" }, setup.pull_url)),
    checkout
      ? h("p", { class: "muted" }, `Run tasks starts from ${checkout}.`)
      : h("form", { class: "form", "data-key": "repository-clone", onsubmit: event => {
        event.preventDefault();
        send(context, { action: "clone", folder: new FormData(event.target).get("folder") }, "repository-clone");
      } },
      field("Folder for the checkout", h("input", { name: "folder", required: true, maxlength: 100, value: name }),
        "Cloned inside the folder Arachne allows for checkouts, then used by Run tasks."),
      h("button", { class: "button" }, "Clone it")));
}

export function repositoryView(context) {
  const title = "Repository and CI";
  if (state.project !== context.project.id) state = { project: context.project.id };
  if (!state.data) {
    if (!state.loading) load(context);
    return { title, body: [loadingState()] };
  }
  const { data } = state;
  const { setup } = data;
  const sent = ["pending", "done"].includes(setup?.state);
  const form = sent ? null : planForm(context, data);
  form?.addEventListener("change", event => pickOffer(event, data.proposals));
  return {
    title,
    lead: data.repository ? "Propose CI that runs the checks you approved." : "Create a GitHub repository with CI checks in its first commit.",
    body: [
      data.repository && outcome(context, data),
      setup && setup.state !== "done" && previewCard(context, data),
      form,
    ],
  };
}
