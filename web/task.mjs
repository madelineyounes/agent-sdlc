import { choice, facts, field, h, webLink } from "./dom.mjs";
import { checkKinds, formatChecks, parseChecks, parseTags } from "./format.mjs";
import { startButton } from "./roadmap.mjs";

function draft(form, task, context) {
  const values = new FormData(form);
  const criteria = values.getAll("criterion");
  const checks = parseChecks(values.get("checks")).map(check => {
    const index = (task?.checks ?? []).findIndex(saved => saved.name === check.name && saved.command === check.command);
    if (index < 0) {
      const proposed = form.enhancedChecks?.get(check.name);
      return proposed && !check.command
        ? { ...check, criteria: proposed.criteria.filter(key => criteria.includes(key)) } : check;
    }
    return { ...check,
      kind: values.get(`check-kind-${index}`) || "",
      required: values.has(`check-required-${index}`),
      criteria: values.getAll(`check-criterion-${index}`).filter(key => criteria.includes(key)),
    };
  });
  return {
    id: task?.id ?? (context.local.newTask ??= crypto.randomUUID()),
    create: !task,
    title: values.get("title"),
    goal: values.get("goal"),
    tags: parseTags(values.get("tags")),
    criteria,
    checks,
    prerequisites: values.getAll("prerequisite"),
    done: values.has("done"),
    milestone: values.get("milestone"),
    milestone_due: values.get("milestone_due"),
  };
}

function enhancement(form, result) {
  const edits = [
    ...result.tags.map(tag => ({ label: `Add tag: ${tag}`, apply: () => {
      form.elements.tags.value = [...parseTags(form.elements.tags.value), tag].join(", ");
    } })),
    ...result.prerequisites.map(([id, title]) => ({ label: `Add prerequisite: ${title}`, apply: () => {
      for (const box of form.querySelectorAll('[name="prerequisite"]')) {
        if (box.value === id) box.checked = true;
      }
    } })),
    ...(result.checks ?? []).map(check => ({ label: `Add check: ${check.name}`, apply: () => {
      (form.enhancedChecks ??= new Map()).set(check.name, check);
      form.elements.checks.value = [form.elements.checks.value.trim(), formatChecks([check])].filter(Boolean).join("\n");
    } })),
  ];
  const count = edits.length;
  const choices = edits.map(({ label }) => {
    const box = h("input", { type: "checkbox", checked: true });
    return { box, node: h("label", { class: "choice" }, box, label) };
  });
  const preview = h("section", { class: "card dashed", "aria-labelledby": "enhance-title", tabindex: -1 },
    h("p", { class: "muted" }, "Enhance preview · nothing changes until you apply"),
    h("h2", { id: "enhance-title" }, count ? `${count} proposed ${count === 1 ? "edit" : "edits"}` : "Nothing to suggest"),
    choices.map(({ node }) => node),
    result.rejected_edges.map(text => h("p", { class: "bad" }, text)),
    h("div", { class: "row" },
      count > 0 && h("button", { class: "primary", type: "button", onclick: () => {
        edits.forEach((edit, index) => { if (choices[index].box.checked) edit.apply(); });
        preview.remove();
        form.querySelector(".primary").focus();
      } }, "Apply edits"),
      h("button", { class: "button", type: "button", onclick: () => { preview.remove(); form.elements.title.focus(); } }, "Discard")));
  return preview;
}

function editor(context, task) {
  const { board, act, request, fail, library, go } = context;
  const others = board.tasks.filter(({ id }) => id !== task?.id);
  const checks = library.filter(({ kind }) => kind === "check");
  const key = `task-${task?.id ?? "new"}`;
  const form = h("form", {
    class: "form", "data-key": key,
    onsubmit: async event => {
      event.preventDefault();
      if (await act("/api/tasks", draft(form, task, context), key) && !task) {
        go(`roadmap/${context.local.newTask}`);
        context.local.newTask = undefined;
      }
    },
  },
  field("Title", h("input", { name: "title", id: "task-title", value: task?.title, required: true, maxlength: 120 })),
  field("Goal", h("textarea", { name: "goal", rows: 3, maxlength: 2000 }, task?.goal)),
  h("fieldset", {}, h("legend", {}, "Acceptance criteria it meets"),
    Object.entries(board.criteria).map(([id, text]) => choice("checkbox", "criterion", id, `${id}: ${text}`, task?.criteria.includes(id)))),
  field("Required checks", h("textarea", { name: "checks", rows: 3 }, formatChecks(task?.checks ?? [])),
    "One per line, as Name: command. Enter only a name for a review by a person."),
  task?.checks.length > 0 && h("details", { "data-key": key }, h("summary", {}, "Check kinds, criteria and gates"),
    task.checks.map((check, index) => h("fieldset", {}, h("legend", {}, check.name),
      field("Kind", h("select", { name: `check-kind-${index}` },
        [["", "Default"], ...Object.entries(checkKinds)]
          .map(([value, label]) => h("option", { value, selected: (check.kind || "") === value }, label)))),
      choice("checkbox", `check-required-${index}`, "on", "Required for approval", check.required !== false),
      Object.entries(board.criteria).filter(([key]) => task.criteria.includes(key)).map(([key, title]) => choice("checkbox", `check-criterion-${index}`, key, `${key}: ${title}`, check.criteria?.includes(key))))),
    h("p", { class: "small muted" }, "Save a new check first. Then set its kind, linked criteria and approval requirement here.")),
  checks.length > 0 && field("Add a check from the Library", h("select", { "aria-label": "Add a check from the Library", onchange: event => {
    const item = checks.find(({ id }) => id === event.target.value);
    event.target.value = "";
    if (!item) return;
    // The name ends at the first colon, so a colon in the title would split it.
    const added = formatChecks([{ name: item.title.replaceAll(": ", " - "), command: item.detail }]);
    form.elements.checks.value = [form.elements.checks.value.trim(), added].filter(Boolean).join("\n");
    form.elements.checks.focus();
  } }, h("option", { value: "" }, "Choose a check"), checks.map(({ id, title }) => h("option", { value: id }, title)))),
  field("Tags", h("input", { name: "tags", value: task?.tags.join(", ") }), "Separate tags with commas."),
  field("Milestone", h("input", { name: "milestone", list: "task-milestones", maxlength: 120, value: task?.milestone,
    onchange: event => {
      const existing = board.tasks.find(other => other.milestone === event.target.value.trim());
      form.elements.milestone_due.value = existing?.milestone_due ?? "";
    } })),
  h("datalist", { id: "task-milestones" }, [...new Set(board.tasks.map(other => other.milestone).filter(Boolean))]
    .map(name => h("option", { value: name }))),
  field("Milestone target date", h("input", { type: "date", name: "milestone_due", value: task?.milestone_due })),
  others.length > 0 && h("fieldset", {}, h("legend", {}, "Prerequisites"),
    others.map(({ id, title }) => choice("checkbox", "prerequisite", id, title, task?.prerequisites.includes(id)))),
  task && choice("checkbox", "done", "on", "Done. Recorded as your decision, without evidence.", task.done),
  h("div", { class: "row" }, h("button", { class: "primary" }, "Save task"),
    h("button", { class: "button", type: "button", onclick: async () => {
      if (!form.reportValidity()) return;
      form.parentElement.querySelector(".dashed")?.remove();
      try {
        const preview = enhancement(form, await request("/api/task-enhancements", draft(form, task, context)));
        form.after(preview);
        preview.focus();
      } catch (failure) {
        fail(failure);
      }
    } }, "Enhance")));
  return form;
}

function linksForm({ act }, task) {
  const url = kind => task.github_links.find(link => link.kind === kind)?.url;
  const locked = ["pending", "published"].includes(task.issue_draft?.state);
  const key = `links-${task.id}`;
  return h("form", { class: "form", "data-key": key, onsubmit: event => {
    event.preventDefault();
    act("/api/task-github-links", { id: task.id, ...Object.fromEntries(new FormData(event.target)) }, key);
  } },
  field("Issue URL", h("input", { name: "issue", type: "url", value: url("issue"), readonly: locked })),
  field("Pull request URL", h("input", { name: "pull", type: "url", value: url("pull") })),
  task.github_links.some(({ stale }) => stale) && h("p", { class: "bad" }, "GitHub did not answer for every link. The last known status is shown."),
  h("button", { class: "button" }, "Save and refresh links"));
}

const issueStates = {
  draft: "Draft saved. Approve it before it can be published.",
  approved: "Approved. Publish it when you are ready.",
  pending: "GitHub has not confirmed the result. Check GitHub before you continue.",
  published: "Published and linked to this task.",
};

export function issueForm({ act, project, plan }, task) {
  const saved = task.issue_draft;
  const locked = ["pending", "published"].includes(saved?.state);
  const usual = plan?.repository ?? /^https:\/\/github\.com\/([^/]+\/[^/]+?)(?:\.git)?\/?$/.exec(project.repository)?.[1];
  const key = `issue-${task.id}`;
  const criteria = task.checks.map(({ name }) => `- [ ] ${name}`).join("\n");
  const send = action => act("/api/task-issue-publication", {
    action, task: task.id, id: saved?.id, ...Object.fromEntries(new FormData(form)),
  }, key);
  const next = { draft: ["approve", "Approve saved draft"], approved: ["publish", "Publish on GitHub"], pending: ["publish", "Check GitHub"] }[saved?.state];
  const advance = next && h("button", { class: "primary", type: "button", onclick: () => send(next[0]) }, next[1]);
  const form = h("form", {
    class: "form", "data-key": key,
    onsubmit: event => { event.preventDefault(); send("save"); },
    // Approval covers the saved text, so an edit has to be saved first.
    oninput: () => {
      const clean = ["repository", "title", "body"].every(name => form.elements[name].value === form.elements[name].defaultValue);
      if (advance) advance.disabled = !clean;
    },
  },
  h("p", { role: "status" }, issueStates[saved?.state] ?? "Nothing is sent to GitHub until you approve and publish."),
  field("Repository", h("input", { name: "repository", value: saved?.repository ?? usual, required: true, maxlength: 140, readonly: locked }), "As owner/name."),
  field("Issue title", h("input", { name: "title", value: saved?.title ?? task.title, required: true, maxlength: 120, readonly: locked })),
  field("Description", h("textarea", { name: "body", rows: 6, required: true, maxlength: 20000, readonly: locked },
    saved?.body ?? [task.goal, criteria].filter(Boolean).join("\n\n"))),
  h("div", { class: "row" }, !locked && h("button", { class: "button" }, "Save issue draft"), advance));
  return form;
}

export function checkApproval({ act }, task) {
  if (!task.checks.some(({ approved }) => !approved)) return null;
  return h("div", { class: "note pink stack" }, h("p", {}, "These checks run on this computer as you. Approve them before they can run or count."),
    h("ul", {}, task.checks.map(({ name, command, required }) => h("li", {}, name, required === false ? " (optional): " : " (required): ", command ? h("code", {}, command) : "reviewed by a person"))),
    h("button", { class: "primary", type: "button", "aria-label": `Approve checks for ${task.title}`,
      onclick: () => act("/api/tasks", { action: "approve-checks", id: task.id, checks: task.checks }) }, "Approve checks"));
}

export function taskPanel(context, task) {
  if (!task) {
    return h("section", { class: "card", "aria-labelledby": "task-panel-title" },
      h("h2", { id: "task-panel-title" }, "Add task"), editor(context));
  }
  const { criteria, spec, tasks } = context.board;
  const issue = task.github_links.find(({ kind }) => kind === "issue");
  const section = (name, title, body) => h("details", { class: "card", "data-key": `${name}-${task.id}` }, h("summary", {}, h("strong", {}, title)), body);
  return h("div", { class: "columns" },
    h("section", { class: "card", "aria-labelledby": "task-panel-title" },
      h("p", { class: "muted" }, `${task.state} · `, issue ? webLink(issue.url, `Issue #${issue.url.split("/").at(-1)}`) : "Not published to GitHub"),
      h("h2", { id: "task-panel-title", tabindex: -1 }, task.title),
      task.needs_review && h("p", { class: "note pink" }, `Planned in revision ${task.created_revision}. Check it against revision ${spec.number}, then confirm it.`),
      facts([
        ["Goal", task.goal],
        ["Acceptance", task.criteria.map(key => h("p", {}, key in criteria ? `${key}: ${criteria[key]}` : `${key} is no longer in the approved spec.`))],
        ["Proved by", task.checks.length ? task.checks.map(({ name, command }) => h("p", {}, `${name}: ${command || "a person reviews this"}`)) : "No required check yet. It cannot merge without one."],
        ["Waits for", task.blockers.map(([, id]) => tasks.find(other => other.id === id)?.title ?? id).join(", ")],
        ["Attempts", task.attempts.length ? h("a", { href: `#agents/${task.attempts[0].id}` }, `${task.attempts.length} so far`) : ""],
      ]),
      checkApproval(context, task),
      startButton(task, context, "primary")),
    h("div", { class: "stack" },
      section("edit", "Edit task", editor(context, task)),
      section("links", "GitHub links", linksForm(context, task)),
      section("issue", "Publish as a GitHub issue", issueForm(context, task))));
}
