import { editorLink, trace } from "./agents.mjs";
import { choice, facts, field, h, webLink } from "./dom.mjs";
import { numberedAttempts, shortCommit, waitingOn } from "./format.mjs";
import { startButton } from "./roadmap.mjs";
import { emptyState, logo } from "./shell.mjs";
import { issueForm } from "./task.mjs";
import { waitingCost } from "./timeline.mjs";

const list = items => items.map(({ title }) => title).join(", ");

function decisionForm(task, attempt, { act }) {
  const key = `answer-${attempt.id}`;
  const { question } = attempt.decision;
  const submit = h("button", { class: "primary", disabled: true }, "Record and resume");
  const form = h("form", { class: "form", "data-key": key, "aria-label": `Answer: ${question.question}`,
    onsubmit: event => {
      event.preventDefault();
      act("/api/attempts", { action: "answer", attempt: attempt.id, ...Object.fromEntries(new FormData(form)) }, key);
    },
    // The coordinator refuses an answer without a reason too.
    oninput: () => {
      const values = new FormData(form);
      submit.disabled = !values.get("answer") || !values.get("reason").trim();
    },
  },
  h("fieldset", {}, h("legend", {}, "Your answer"), question.options.map(option => choice("radio", "answer", option, option))),
  field("Why did you choose this?", h("textarea", { name: "reason", rows: 3, required: true, maxlength: 4000, placeholder: "In your own words. Learn will quote this later." }), "Required, and saved to the decision record."),
  h("p", { class: "muted" }, "Choose an answer and give your reason to continue."), submit);
  return form;
}

const anchorText = anchor => ({ question: "the question", recommendation: "the recommendation" })[anchor] ?? `“${anchor}”`;

// Comments on parts of a question, saved in the coordinator.
function comments(attempt, { act }) {
  const { question } = attempt.decision;
  const key = `comment-${attempt.id}`;
  const add = event => {
    event.preventDefault();
    const { anchor, text } = event.target.elements;
    act("/api/attempts", { action: "comment", attempt: attempt.id, anchor: anchor.value, text: text.value }, key);
  };
  const reply = note => () => {
    const form = document.querySelector(`form[data-key="${key}"]`);
    const { anchor, text } = form.elements;
    anchor.value = note.anchor;
    const quote = note.text.split("\n").at(-1).slice(0, 120);
    text.value = `Re: "${quote}"\n${text.value}`;
    text.dispatchEvent(new Event("input", { bubbles: true }));
    text.focus();
  };
  const resolve = (note, resolved) => () => act("/api/attempts", { action: "resolve", comment: note.id, resolved });
  return h("section", { class: "stack", "aria-labelledby": `comments-${attempt.id}` },
    h("h3", { id: `comments-${attempt.id}` }, `Comments · ${attempt.comments.filter(note => !note.resolved).length} open`),
    attempt.comments.length
      ? h("ul", { class: "plain stack" }, attempt.comments.map(note => h("li", { class: note.resolved ? "comment resolved" : "comment" },
        h("p", { class: "small muted" }, `On ${anchorText(note.anchor)} · ${new Date(note.at).toLocaleString()}${note.resolved ? " · Resolved" : ""}`),
        h("p", {}, note.text),
        h("button", { class: "button", type: "button", onclick: () => {
          const reason = document.querySelector('form[data-key="answer-' + attempt.id + '"] textarea[name="reason"]');
          const next = [reason.value, note.text].filter(Boolean).join("\n");
          if (next.length > reason.maxLength) {
            reason.setCustomValidity("Shorten the reason before adding this comment.");
            reason.oninput = () => reason.setCustomValidity("");
            reason.reportValidity();
            return;
          }
          reason.value = next;
          reason.dispatchEvent(new Event("input", { bubbles: true }));
          reason.focus();
        } }, "Add to decision record"),
        h("button", { class: "button", type: "button", onclick: reply(note) }, "Reply"),
        h("button", { class: "button", type: "button", onclick: resolve(note, !note.resolved) }, note.resolved ? "Undo resolution" : "Resolve"))))
      : h("p", { class: "muted" }, "No comments yet. Note anything you want to remember while you decide."),
    h("form", { class: "stack", "data-key": key, onsubmit: add },
      field("About", h("select", { name: "anchor" },
        ["question", "recommendation", ...question.options].map(anchor => h("option", { value: anchor }, anchorText(anchor))))),
      field("Comment", h("textarea", { name: "text", rows: 2, required: true, maxlength: 4000 })),
      h("button", { class: "button", type: "submit" }, "Add comment")));
}

function questionPanel(task, context) {
  const { board, route } = context;
  const [attempt] = task.attempts;
  const { question } = attempt.decision;
  const { number } = numberedAttempts(board.tasks).find(row => row.attempt.id === attempt.id);
  const blocked = [task, ...waitingOn(board.tasks, task.id)];
  const free = board.tasks.filter(other => !other.done && !blocked.includes(other));
  const evidence = route[2] === "evidence";
  const tab = (href, text, current) => h("a", { href, "aria-current": current && "page" }, text);
  const criteria = task.criteria.filter(key => key in board.criteria).map(key => h("p", {}, `${key}: ${board.criteria[key]}`));
  return [
    h("p", { class: "row" }, h("span", { class: "pill wait" }, "Agent question"), h("span", { class: "pill" }, `Blocks ${blocked.length} ${blocked.length === 1 ? "task" : "tasks"}`),
      attempt.comments.length > 0 && h("a", { class: "pill", href: `#comments-${attempt.id}` }, `${attempt.comments.length} ${attempt.comments.length === 1 ? "comment" : "comments"}`)),
    h("h2", {}, question.question),
    h("p", { class: "muted" }, `Asked by attempt ${number} on ${task.title}. Work paused in its worktree, started from ${shortCommit(attempt.starting_commit)}.`),
    h("nav", { class: "tabs", "aria-label": "Decision" },
      tab(`#needs/${task.id}`, "Context", !evidence), tab(`#needs/${task.id}/evidence`, "Evidence", evidence)),
    evidence ? [
      facts([["Verdict", question.verdict || "No verdict provided"],
        ["Confidence", question.confidence || "Unknown"], ["How checked", question.method || "No method supplied"],
        ["What would change it", question.reconsider || "No conditions supplied"]]),
      (question.diffs ?? []).map(change => h("details", { class: "card" },
        h("summary", {}, change.option + " / " + change.file), h("pre", {}, change.diff))),
      h("h3", {}, "What the agent points to"),
      question.evidence.length
        ? h("ul", {}, question.evidence.map(item => h("li", {}, webLink(item, item))))
        : h("p", { class: "muted" }, "The agent gave no evidence for this question."),
      h("p", { class: "small muted" }, "File paths are relative to its worktree. This comes from the agent, so check it."),
      editorLink(attempt.worktree, "Open worktree in VS Code"),
      h("h3", {}, "What it did first"), trace(attempt),
    ] : [
      h("h3", {}, "Background"),
      facts([["The task", task.goal || task.title], ["What the spec says", criteria.length ? criteria : "No criterion is linked to this task."],
        ["Waiting on this", list(blocked)], ["Time and cost", waitingCost(board.tasks, blocked)],
        ["Not affected", list(free) || "No other open task"]]),
    ],
    // The answer is given on Context. It stays on the page, hidden, while the
    // evidence is open, so what the builder chose so far is kept.
    evidence && h("a", { class: "button", href: `#needs/${task.id}` }, "Back to your decision"),
    h("div", { class: "stack", hidden: evidence },
      h("div", { class: "note" }, h("strong", {}, "Agent's recommendation"), h("p", {}, question.recommendation)),
      question.comparison && h("p", {}, question.comparison),
      question.costs?.length > 0 && facts(question.options.map((option, index) => [option, question.costs[index]])),
      question.example && h("div", {}, h("h3", {}, "Worked example"), h("p", {}, question.example)),
      h("details", { class: "card" }, h("summary", {}, "Discuss with Arachne"),
        h("p", {}, "Your message and the agent's question, options and evidence go to OpenAI. Work stays paused. The reply appears in Comments."),
        h("form", { class: "stack", "data-key": `discuss-${attempt.id}`, onsubmit: event => {
          event.preventDefault();
          context.act("/api/attempts", { action: "discuss", attempt: attempt.id, prompt: event.target.elements.prompt.value }, `discuss-${attempt.id}`);
        } }, field("Your question", h("textarea", { name: "prompt", required: true, maxlength: 1000 })),
        h("button", { type: "submit" }, "Ask Arachne"))),
      h("button", { type: "button", class: "button", onclick: () =>
        context.act("/api/attempts", { action: "evidence", attempt: attempt.id }) }, "Ask for more evidence"),
      decisionForm(task, attempt, context),
      comments(attempt, context)),
  ];
}

function problemPanel(task, context) {
  const { problem } = task;
  const others = context.board.tasks.filter(({ id }) => problem.tasks.includes(id));
  const conflict = problem.kind === "conflict";
  return [
    h("p", {}, h("span", { class: "pill fail" }, conflict ? "Conflict" : "Checks failed together")),
    h("h2", {}, `${task.title} ${conflict ? "conflicts with" : "fails checks with"} ${list(others) || "approved work"}`),
    h("p", {}, `Commit ${shortCommit(problem.commit)} was not added. Approved work is unchanged.`),
    h("h3", {}, conflict ? "Files both tasks changed" : "Failed checks"),
    h("ul", {}, problem.details.map(text => h("li", {}, text))),
    h("p", {}, "Start the task again to redo it on top of the approved work."),
    h("button", { class: "primary", type: "button", disabled: !context.runner || !context.board.checkout,
      onclick: () => context.act("/api/attempts", { action: "start", id: task.id, runner: context.runner }) }, "Start again"),
  ];
}

function heldPanel(task, { act }) {
  const [attempt] = task.attempts;
  const { result } = attempt;
  const held = result.outcome === "held";
  const collect = files => act("/api/attempts", { action: "collect", attempt: attempt.id, files });
  return [
    h("p", {}, h("span", { class: "pill wait" }, "Commit paused")),
    h("h2", {}, held ? "These files look like secrets" : "The work could not be committed"),
    held ? h("ul", {}, result.files.map(name => h("li", {}, h("code", {}, name)))) : h("p", { class: "alert-box" }, result.note),
    h("p", {}, "The work is safe in its worktree and nothing was pushed.", held && " Remove the files and check again, or include them if they hold no secrets."),
    h("div", { class: "row" }, h("button", { class: "primary", type: "button", onclick: () => collect([]) }, "Check again"),
      held && h("button", { class: "button", type: "button", onclick: () => collect(result.files) }, "Include these files"),
      editorLink(attempt.worktree, "Open worktree in VS Code")),
  ];
}

function panel(need, context) {
  const task = context.board?.tasks.find(({ id }) => id === need.task);
  const link = (href, text) => h("a", { class: "primary", href }, text);
  if (need.kind === "question") return questionPanel(task, context);
  if (need.kind === "problem") return problemPanel(task, context);
  if (need.kind === "held") return heldPanel(task, context);
  const intro = [h("h2", {}, need.title), h("p", {}, need.detail, ".")];
  if (need.kind === "merge") {
    return [...intro, h("p", {}, "Look at its checks and changes before you decide."), link(`#merge/${task.id}`, "Open Ready to merge")];
  }
  if (need.kind === "confirm") {
    return [...intro, h("p", {}, `Read ${task.title} against revision ${context.board.spec.number} before you confirm it.`),
      h("div", { class: "row" }, h("a", { class: "button", href: `#roadmap/${task.id}` }, "Read the task"), startButton(task, context, "primary"))];
  }
  if (need.kind === "issue") return [...intro, issueForm(context, task)];
  return [...intro, link("#specs", "Review the draft")];
}

export function needsView(context) {
  const { needs, board, route } = context;
  const decided = (board?.tasks ?? []).flatMap(task => task.attempts.filter(({ decision }) => decision?.answer).map(({ decision }) => ({ task, decision })));
  const history = decided.length > 0 && h("details", { class: "card", "data-key": "decisions", open: route[1] === "history" },
    h("summary", {}, `Decision history · ${decided.length} recorded`),
    h("ul", { class: "plain stack" }, decided.map(({ task, decision }) => h("li", {}, h("strong", {}, decision.question.question),
      h("p", {}, `${decision.answer}. ${decision.reason}`), h("p", { class: "small muted" }, task.title)))));
  if (!needs.length) {
    return { title: "Needs you", body: [emptyState("Nothing needs you", "Questions, reviews, and approvals appear here.",
      h("a", { class: "button", href: "#roadmap" }, "Open the roadmap")), history] };
  }
  const selected = needs.find(({ task }) => task && task === route[1]) ?? needs[0];
  return { title: "Needs you", body: [h("div", { class: "split" },
    h("div", { class: "stack" }, h("ul", { class: "plain" }, needs.map(need => h("li", {},
      h("a", { class: "card pick", href: `#needs/${need.task || "spec"}`, "aria-current": need === selected && "true" },
        h("strong", {}, need.title), h("span", { class: "small muted" }, [need.detail, need.about].filter(Boolean).join(" · ")))))),
    history,
    selected.kind === "question" && h("div", { class: "stack", style: "padding: 0 30px; text-align: center" }, logo({ one: true }),
      h("p", { class: "small muted" }, `${selected.about} is resting while you decide. Take your time.`))),
    h("section", { class: "card", "aria-label": selected.title }, panel(selected, context)))] };
}
