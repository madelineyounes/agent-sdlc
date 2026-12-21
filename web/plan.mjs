import { choice, field, h, webLink } from "./dom.mjs";
import { markdown } from "./markdown.mjs";
import { emptyState } from "./shell.mjs";

const url = "/api/plan";

export function onGitHub(repository) {
  return /^https:\/\/github\.com\/[^/]+\/[^/]+/i.test(repository);
}

function attempt(context, work) {
  return async event => {
    event.preventDefault();
    const { currentTarget } = event;
    currentTarget.disabled = true;
    try {
      await work(event);
    } catch (failure) {
      context.fail(failure);
    } finally {
      currentTarget.disabled = false;
    }
  };
}

function readButton(context, text, style) {
  return h("button", { class: style, type: "button", onclick: attempt(context, async () => {
    context.say("Reading the plan from GitHub");
    context.plan = (await context.request(url, { action: "read" })).plan;
    context.say("The plan is up to date");
    context.paint();
  }) }, text);
}

function issueRow(issue, { board }) {
  const task = board?.tasks.find(({ github_links: links }) => links.some(link => link.url === issue.url));
  const about = [issue.steps > 0 && `${issue.done} of ${issue.steps} steps done`, ...issue.labels].filter(Boolean).join(" · ");
  return h("li", {},
    task ? h("p", {}, h("span", { class: "pill pass" }, "On the roadmap"), " ", h("a", { href: `#roadmap/${task.id}` }, `#${issue.number} ${issue.title}`))
      : choice("checkbox", "issue", issue.number, [h("strong", {}, `#${issue.number} ${issue.title}`), about && h("span", { class: "small muted" }, h("br"), about)]),
    h("details", { "data-key": `issue-${issue.number}` }, h("summary", { class: "small" }, `Read issue #${issue.number}`),
      markdown(issue.body || "No description.", issue.url), h("p", {}, webLink(issue.url, "Open on GitHub"))));
}

function milestones(plan, context) {
  const groups = [...plan.milestones.filter(({ state, title }) => state === "open" || plan.issues.some(({ milestone }) => milestone === title)),
    { title: "", description: "" }];
  return groups.map(group => {
    const issues = plan.issues.filter(({ milestone }) => milestone === group.title);
    if (!group.title && !issues.length) return null;
    const total = group.open + group.closed;
    return h("section", { class: "card", "aria-label": group.title || "No milestone" },
      h("h3", {}, group.title || (plan.milestones.length ? "No milestone" : "Open issues")),
      group.title && h("p", { class: "small muted" }, `${group.closed} of ${total} closed`, group.due && ` · due ${group.due}`),
      total > 0 && h("div", { class: "meter" }, h("i", { style: `width:${(group.closed / total) * 100}%` })),
      group.description && markdown(group.description, plan.url),
      issues.length ? h("ul", { class: "plain stack" }, issues.map(issue => issueRow(issue, context))) : h("p", { class: "muted" }, "No open issues."));
  });
}

function documents(plan) {
  return h("section", { class: "stack", "aria-labelledby": "documents-title" }, h("h2", { id: "documents-title" }, "Documents"),
    plan.documents.length ? plan.documents.map(item => h("div", { class: "card" },
      choice("checkbox", "document", item.path, [h("strong", {}, item.title), h("br"), h("code", {}, item.path)]),
      h("details", { "data-key": `document-${item.path}` }, h("summary", {}, `Read ${item.path}`), markdown(item.text, item.url),
        item.cut && h("p", { class: "note" }, "This document is longer than Arachne shows."),
        h("p", {}, webLink(item.url, "Open on GitHub")))))
      : h("p", { class: "muted" }, "No planning documents were found. Arachne looks for Markdown such as a README, a roadmap, or files in docs."),
    plan.more_documents > 0 && h("p", { class: "note" }, "This repository has more documents than are shown here."));
}

function build(context, plan) {
  const { spec, board, project } = context;
  const form = () => document.querySelector("#existing-plan");
  const chosen = () => {
    const values = new FormData(form());
    return { issues: values.getAll("issue").map(Number), documents: values.getAll("document") };
  };
  const drafts = `/prototype/plan.html?${new URLSearchParams({ project: project.id })}#spec-title`;
  const toDraft = attempt(context, async () => {
    context.spec = await context.request(url, { action: "draft", revision: spec.latest?.number ?? null, ...chosen() });
    location.assign(drafts);
  });
  const toBoard = attempt(context, async () => {
    const { issues } = chosen();
    if (!issues.length) throw new Error("Choose at least one issue to add to the roadmap.");
    if (await context.act(url, { action: "tasks", issues }, "existing-plan")) context.go("roadmap");
  });
  return h("section", { class: "card", "aria-labelledby": "build-title" }, h("h2", { id: "build-title" }, "Build on this plan"),
    h("p", {}, "Tick issues and documents below, then choose where they go. Nothing changes on GitHub."),
    h("div", { class: "row" },
      h("button", { class: board ? "button" : "primary", type: "button", onclick: toDraft }, "Add to the spec draft"),
      board && h("button", { class: "primary", type: "button", onclick: toBoard }, "Add issues to the roadmap")),
    h("p", { class: "small muted" }, "In the draft, each unfinished checklist item becomes an acceptance criterion, or the issue title if it has none. Documents become sources. You approve the draft before any work starts.",
      board ? " A roadmap task links to its issue, and waits for the issues it says block it." : " After that you can add the issues to the roadmap."),
    h("div", { class: "row" },
      h("a", { class: "button", href: `/prototype/plan.html?${new URLSearchParams({ project: project.id })}#brainstorm-title` }, "Add your own notes"),
      board && h("a", { class: "button", href: "#roadmap/new" }, "Add a new task")));
}

const count = (items, name) => `${items.length} ${name}${items.length === 1 ? "" : "s"}`;

export function planView(context) {
  const { plan, project } = context;
  const view = { title: "Existing plan" };
  if (!onGitHub(project.repository)) {
    return { ...view, body: [emptyState("No GitHub repository", "This project has no GitHub repository attached. Attach one from Welcome to see what it already plans.",
      h("a", { class: "primary", href: "/web/index.html#attach" }, "Attach a repository"))] };
  }
  if (!plan) {
    return { ...view, body: [emptyState("Not read yet", `Read the documents, milestones, and open issues in ${project.repository.replace(/^https:\/\/github\.com\//i, "")}.`,
      readButton(context, "Read from GitHub", "primary"))] };
  }
  return {
    ...view,
    lead: plan.description || `What ${plan.repository} already documents.`,
    note: `Read ${new Date(plan.read_at).toLocaleString()}`,
    actions: [readButton(context, "Read again", "primary")],
    body: [
      h("p", {}, webLink(plan.url, plan.repository), ` · ${count(plan.documents, "document")} · ${count(plan.issues, "open issue")} · ${count(plan.pulls, "open pull request")}`),
      build(context, plan),
      h("form", { id: "existing-plan", class: "columns", "data-key": "existing-plan", onsubmit: event => event.preventDefault() },
        h("section", { class: "stack", "aria-labelledby": "issues-title" }, h("h2", { id: "issues-title" }, "Milestones and open issues"),
          milestones(plan, context),
          !plan.issues.length && h("p", { class: "muted" }, "No open issues."),
          plan.more_issues && h("p", { class: "note" }, "Only the first 500 open issues and pull requests are shown."),
          plan.pulls.length > 0 && h("section", { class: "card" }, h("h3", {}, "Open pull requests"),
            h("ul", {}, plan.pulls.map(pull => h("li", {}, webLink(pull.url, `#${pull.number} ${pull.title}`), pull.draft && " (draft)"))))),
        documents(plan)),
    ],
  };
}

export function attachForm(done) {
  const error = h("p", { class: "alert-box", role: "alert" });
  const button = h("button", { class: "primary" }, "Attach and read its plan");
  return h("form", { class: "card form", id: "attach", "aria-labelledby": "attach-title", onsubmit: async event => {
    event.preventDefault();
    const { repository, name } = event.target.elements;
    error.textContent = "";
    button.disabled = true;
    button.textContent = "Reading from GitHub";
    try {
      await done({ action: "attach", id: crypto.randomUUID(), repository: repository.value, name: name.value });
    } catch (failure) {
      error.textContent = failure.message;
      button.disabled = false;
      button.textContent = "Attach and read its plan";
    }
  } },
  h("h3", { id: "attach-title" }, "Attach a repository"),
  field("GitHub repository", h("input", { name: "repository", required: true, maxlength: 2048, placeholder: "owner/name" }), "Its address or owner/name. A private one needs AGENT_SDLC_GITHUB_TOKEN."),
  field("Project name (optional)", h("input", { name: "name", maxlength: 120 })),
  h("p", { class: "small muted" }, "Reads its planning documents, milestones, and open issues. Nothing changes on GitHub."),
  error, button);
}
