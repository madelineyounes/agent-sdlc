import { field, h, webLink } from "./dom.mjs";
import { shortCommit } from "./format.mjs";
import { emptyState } from "./shell.mjs";
import { sourceItem } from "./sources.mjs";

// Describe why a task's commit looks the way it does, and whether anyone said so.
export function explainChoice(task, criteria) {
  const candidate = task.attempts.find(({ result }) => result?.outcome === "candidate")?.result.commit;
  const commit = task.approved_commit || candidate;
  if (!commit) return null;
  const decisions = task.attempts.map(({ decision }) => decision).filter(decision => decision?.answer);
  const confirmed = task.reasons.find(([made]) => made === commit)?.[1];
  const met = task.criteria.filter(key => key in criteria).map(key => `${key}: ${criteria[key]}`);
  return {
    commit, decisions, confirmed, met,
    inferred: confirmed || decisions.length ? null : task.goal || met.join("\n") || task.title,
  };
}

function reasons(task, choice, { act }) {
  const key = `reason-${task.id}`;
  return [
    choice.confirmed && h("div", { class: "card" }, h("span", { class: "pill" }, "Your reason"), h("p", {}, choice.confirmed)),
    choice.decisions.map(({ question, answer, reason }) => h("div", { class: "card" },
      h("span", { class: "pill" }, "From your decision record"), h("h4", {}, question.question),
      h("p", {}, `You chose: ${answer}`), h("p", {}, `Because: ${reason}`))),
    choice.inferred && h("form", { class: "card dashed form", "data-key": key, "aria-label": `Inferred reason for ${task.title}`, onsubmit: event => {
      event.preventDefault();
      act("/api/tasks", { action: "confirm-reason", id: task.id, commit: choice.commit, reason: event.target.elements.reason.value }, key);
    } },
    h("span", { class: "pill dashed" }, "Inferred · no decision explains this"),
    field("Inferred reason", h("textarea", { name: "reason", rows: 3, maxlength: 4000, required: true }, choice.inferred),
      "This comes from the task. Reword it if needed, then confirm it as your reason."),
    h("button", { class: "button" }, "Confirm and record it")),
  ];
}

function evidence(task, choice, spec) {
  const pull = task.github_links.find(({ kind }) => kind === "pull");
  const tile = (kind, ...body) => h("li", { class: "card" }, h("span", { class: "small muted" }, kind), h("br"), body);
  return h("ul", { class: "plain evidence" },
    tile(`Spec revision ${spec.number}`, h("a", { href: "#specs" }, `Approved because: ${spec.rationale}`)),
    choice.met.map(text => tile("Criterion met", h("strong", {}, text))),
    tile(task.approved_commit ? "Approved commit" : "Commit waiting for approval", h("code", { title: choice.commit }, shortCommit(choice.commit))),
    pull && tile("Pull request", webLink(pull.url, "Open its pull request")),
    choice.decisions.map(({ question }) => tile("Decision", h("strong", {}, question.question))));
}

function detail(task, choice, context) {
  const { spec } = context.board;
  const short = choice.confirmed || choice.decisions[0]?.reason || choice.inferred;
  return h("article", { class: "card stack", "aria-labelledby": "choice-title" },
    h("span", { class: task.approved_commit ? "pill pass" : "pill wait" }, `${task.approved_commit ? "Built in" : "Waiting for approval ·"} ${shortCommit(choice.commit)}`),
    h("h2", { id: "choice-title" }, `Why ${task.title} is built this way`),
    h("div", { class: "note pink" }, h("strong", {}, "Short answer"), h("p", {}, short)),
    h("h3", {}, "Why this choice"), reasons(task, choice, context),
    h("h3", {}, "Linked evidence"), evidence(task, choice, spec),
    h("h3", {}, "Sources for this revision"),
    spec.sources.length ? h("ul", {}, spec.sources.map(source => sourceItem(source, id => `#library/${id}`)))
      : h("p", { class: "muted" }, "The approved spec has no sources."));
}

export function learnView(context) {
  const { board, route: [, selected] } = context;
  const title = "Learn";
  const lead = "Why each piece of finished work is the way it is. Explanations link to your decisions, specs, code and sources.";
  const choices = (board?.tasks ?? []).map(task => ({ task, choice: explainChoice(task, board.criteria) })).filter(({ choice }) => choice);
  if (!choices.length) {
    return { title, lead, body: [emptyState("Nothing to explain yet", "A task appears here once an attempt leaves a commit.",
      h("a", { class: "button", href: "#roadmap" }, "Open the roadmap"))] };
  }
  const current = choices.find(({ task }) => task.id === selected) ?? choices[0];
  return {
    title, lead,
    body: [h("div", { class: "split" },
      h("nav", { class: "stack", "aria-labelledby": "choices-title" }, h("h2", { id: "choices-title", class: "eyebrow" }, "Choices in this project"),
        h("ul", { class: "plain" }, choices.map(({ task, choice }) => h("li", {}, h("a", {
          class: "card pick", href: `#learn/${task.id}`, "aria-current": task === current.task && "page",
        }, h("strong", {}, `Why ${task.title} is built this way`),
        h("span", { class: "small muted" }, choice.inferred ? "Inferred · confirm it" : task.approved_commit ? "Approved" : "Waiting for approval")))))),
      detail(current.task, current.choice, context))],
  };
}
