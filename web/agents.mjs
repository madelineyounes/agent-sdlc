import { facts, field, h } from "./dom.mjs";
import { active, checkSummary, clock, duration, mergeable, money, numberedAttempts, shortCommit } from "./format.mjs";
import { tabs } from "./health.mjs";
import { PROVIDER_NAMES } from "./routes.mjs";
import { emptyState } from "./shell.mjs";

function status(attempt, review) {
  if (attempt.status === "queued") return ["Queued", "run"];
  if (attempt.status === "running") return [`Running · ${duration(attempt.created_at)}`, "run"];
  if (attempt.status === "paused") return ["Paused by you", "wait"];
  if (attempt.status === "needs_input") return attempt.decision?.answer ? ["Answered", ""] : ["Paused · needs you", "wait"];
  if (attempt.status !== "succeeded") return [attempt.status[0].toUpperCase() + attempt.status.slice(1), "fail"];
  if (review?.attempt === attempt.id) {
    if (review.busy) return ["Checks running", "run"];
    if (mergeable(review)) return ["Checks passed", "pass"];
    if (review.checks.some(check => check.required !== false && check.status === "failed")) return ["Check failed", "fail"];
    return ["Waiting for checks", ""];
  }
  return [{ candidate: "Finished", "no changes": "No changes", held: "Paused · needs you", error: "Not committed" }[attempt.result?.outcome] ?? "Finished",
    attempt.result?.outcome === "held" ? "wait" : ""];
}

function pill([text, style]) {
  return h("span", { class: `pill ${style}` }, text);
}

export function editorLink(path, text = "Open in VS Code") {
  const address = encodeURI(path.startsWith("/") ? path : `/${path.replaceAll("\\", "/")}`);
  return h("a", { class: "button", href: `vscode://file${address}` }, text);
}

export function trace(attempt) {
  if (!attempt.events.length) return h("p", { class: "muted" }, "Nothing reported yet.");
  return h("ol", { class: "plain trace" }, attempt.events.map(([kind, message, at]) => h("li", {},
    h("time", { datetime: at }, clock(at)), h("span", {}, kind === "guidance" ? `Your guidance: ${message}` : message || kind[0].toUpperCase() + kind.slice(1).replace("_", " ")))));
}

// Pause, resume, or guide the latest attempt, where its runner can stop safely.
function controls(task, attempt, runner, { act }) {
  if (task.attempts[0]?.id !== attempt.id || !["running", "paused"].includes(attempt.status)) return null;
  if (!runner?.stop) {
    return h("p", { class: "note pink" }, `${attempt.runner} can't be paused, guided, or stopped: stopping its live session safely has not been verified.`);
  }
  const running = attempt.status === "running";
  const key = `guide-${attempt.id}`;
  const send = event => {
    event.preventDefault();
    act("/api/attempts", { action: "guide", attempt: attempt.id, guidance: event.target.elements.guidance.value }, key);
  };
  return h("div", { class: "stack" },
    h("div", { class: "row" }, running
      ? h("button", { class: "button", type: "button", onclick: () => act("/api/attempts", { action: "pause", attempt: attempt.id }) }, "Pause")
      : h("button", { class: "primary", type: "button", onclick: () => act("/api/attempts", { action: "resume", attempt: attempt.id }) }, "Resume"),
      running && h("button", { class: "button", type: "button", onclick: () => act("/api/attempts", { action: "stop", attempt: attempt.id }) }, "Stop now")),
    h("form", { class: "stack", "data-key": key, onsubmit: send },
      field("Send guidance", h("textarea", { name: "guidance", rows: 2, required: true, maxlength: 4000 }),
        running ? "The agent pauses, then carries on in the same worktree with your message." : "The agent resumes with your message."),
      h("button", { class: "button", type: "submit" }, running ? "Send guidance" : "Resume with guidance")));
}

function detail({ task, attempt, number }, context) {
  const { board, runners } = context;
  const { result, decision } = attempt;
  const review = board.reviews[task.id];
  const runner = runners.find(({ id }) => id === attempt.runner_id);
  const running = active.includes(attempt.status);
  return h("section", { class: "card", "aria-labelledby": "attempt-title" },
    h("div", { class: "row spread" },
      h("div", {}, h("p", { class: "muted" }, `Attempt ${number} · Started ${new Date(attempt.created_at).toLocaleString()} from ${shortCommit(attempt.starting_commit)}`),
        h("h2", { id: "attempt-title" }, task.title)),
      h("div", { class: "row" }, attempt.worktree && editorLink(attempt.worktree, "Open worktree in VS Code"),
        review?.attempt === attempt.id && h("a", { class: "button", href: `#merge/${task.id}` }, "Open its result"),
        decision && !decision.answer && h("a", { class: "primary", href: `#needs/${task.id}` }, "Answer its question"))),
    controls(task, attempt, runner, context),
    attempt.changes && h("p", { class: "note pink" }, h("strong", {}, "You asked for: "), attempt.changes),
    decision?.answer && h("p", { class: "note" }, h("strong", {}, `${decision.question.question} `), `You answered: ${decision.answer}. ${decision.reason}`),
    h("div", { class: "columns" },
      h("div", { class: "stack" }, h("h3", {}, "Trace"), h("p", { class: "small muted" }, "The latest 20 events."), trace(attempt)),
      h("div", { class: "stack" }, h("h3", {}, "Run"), facts([
        ["Status", pill(status(attempt, review))],
        ["Runner", `${attempt.runner} ${attempt.version}`],
        ["Model", attempt.model ? `${attempt.model} (${attempt.host === "local" ? `on this computer through ${PROVIDER_NAMES[attempt.provider || "ollama"]}` : "hosted"})` : "The runner's default"],
        ["Route", attempt.route || "Chosen by you under Run with"],
        ["Routes revision", attempt.route_revision && `Number ${attempt.route_revision}`],
        ["Fallback", attempt.fallback],
        ["Time", running ? "" : duration(attempt.created_at, attempt.finished_at || undefined)],
        ["Cost", running ? "Reported when it ends" : money(attempt.dollars)],
        ["Tokens", running ? "" : `${attempt.input_tokens ?? "Unknown"} in, ${attempt.output_tokens ?? "unknown"} out`],
        ["Automatic retry", attempt.retry && `Number ${attempt.retry}`],
        ["Session", attempt.session_id],
        ["Worktree", attempt.worktree],
        ["Branch", result?.branch],
        ["Result", result?.note || (review?.attempt === attempt.id ? checkSummary(review) : "")],
      ]),
      running && h("p", { class: "small muted" }, runner?.stop
        ? "It stops at the limits in Settings, or when you stop Arachne."
        : "Stopping this runner has not been verified. It ends at the limits in Settings, or when you stop Arachne."))));
}

export function agentsView(context) {
  const { board, route } = context;
  const rows = board ? numberedAttempts(board.tasks) : [];
  const view = { title: "Agents", tabs: tabs("agents"), lead: "Every attempt is one agent's try at a task. It runs from a recorded starting commit in its own copy of the code." };
  if (!rows.length) {
    return { ...view, body: [emptyState("No attempts yet", "Start a ready task and its attempt appears here.",
      h("a", { class: "primary", href: "#roadmap" }, "Open the roadmap"))] };
  }
  const selected = rows.find(({ attempt }) => attempt.id === route[1]) ?? rows[0];
  const measured = rows.map(({ attempt }) => attempt.dollars).filter(value => value !== null);
  const running = rows.filter(({ attempt }) => active.includes(attempt.status)).length;
  const unknown = rows.length - measured.length - running;
  return {
    ...view,
    note: `${running} running · ${money(measured.reduce((sum, value) => sum + value, 0))} measured${unknown ? `, ${unknown} unknown` : ""}`,
    body: [
      h("div", { class: "card table-card scroll", "data-scroll": "attempts" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Attempt", "Task", "Runner", "Model", "Host", "Worktree", "Cost", "Status"].map(name => h("th", { scope: "col" }, name)))),
        h("tbody", {}, rows.map(row => h("tr", { "data-current": row === selected },
          h("th", { scope: "row" }, h("a", { href: `#agents/${row.attempt.id}`, "aria-current": row === selected && "true", "aria-label": `Attempt ${row.number}` }, `#${row.number}`)),
          h("td", {}, row.task.title), h("td", {}, `${row.attempt.runner} ${row.attempt.version}`),
          h("td", {}, row.attempt.model || "Runner default"), h("td", {}, row.attempt.host || "Unknown"),
          h("td", {}, row.attempt.worktree ? editorLink(row.attempt.worktree, row.attempt.worktree) : "Not recorded"),
          h("td", {}, active.includes(row.attempt.status) ? "" : money(row.attempt.dollars)),
          h("td", {}, pill(status(row.attempt, board.reviews[row.task.id])))))))),
      detail(selected, context),
    ],
  };
}
