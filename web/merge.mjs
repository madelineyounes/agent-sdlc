import { editorLink } from "./agents.mjs";
import { impact } from "./codemap.mjs";
import { facts, field, h, webLink } from "./dom.mjs";
import { active, checkKind, checkSummary, checkTime, duration, mergeable, money, numberedAttempts, shortCommit } from "./format.mjs";
import { emptyState, logo } from "./shell.mjs";
import { checkApproval } from "./task.mjs";

const url = "/api/reviews";

function confirmMerge(task, review, { act, project }) {
  const key = `merge-${review.commit}`;
  const cancel = h("button", { class: "button", type: "button", onclick: () => dialog.close() }, "Cancel");
  const dialog = h("dialog", { "aria-labelledby": "merge-title", onclose: () => dialog.remove() },
    h("form", { class: "form", onsubmit: event => {
      event.preventDefault();
      const launch = event.target.elements.launch.value;
      dialog.close();
      act(url, { action: "approve", id: task.id, commit: review.commit, launch }, key);
    } },
    h("h2", { id: "merge-title" }, `Merge ${shortCommit(review.commit)}?`),
    h("ul", {},
      h("li", {}, "Adds ", h("strong", {}, task.title), " to the approved work on ", h("code", {}, `arachne/integration-${project.id.slice(0, 8)}`)),
      h("li", {}, "Runs the checks for all approved tasks again on the combined code"),
      h("li", {}, "Leaves main and GitHub unchanged. Merge the pull request there when you are ready.")),
    field("Command that opens the prototype", h("input", { name: "launch", value: review.launch, required: true, maxlength: 500 }), "Saved with the approved commit. It runs without a shell."),
    h("div", { class: "row" }, cancel, h("button", { class: "primary" }, "Approve and merge"))));
  document.body.append(dialog);
  dialog.showModal();
  cancel.focus();
}

function resultCell(task, check, review, { act }) {
  const words = { passed: ["Passed", "pass"], failed: ["Failed", "fail"], missing: ["Not run", ""], unapproved: ["Needs approval", "wait"] };
  const [text, style] = words[check.status];
  if (!check.command && check.status !== "unapproved" && !review.approved) {
    const key = `review-${review.commit}-${check.name}`;
    return [h("span", { class: `pill ${style}` }, check.status === "missing" ? "Your review" : text),
      h("details", { "data-key": `open-${key}` }, h("summary", {}, check.status === "missing" ? "Record your review" : "Change your review"),
        h("form", { class: "form", "data-key": key, onsubmit: event => {
          event.preventDefault();
          act(url, { action: "review", id: task.id, commit: review.commit, check: check.name, result: event.submitter.value,
            note: event.target.elements.note.value }, key);
        } }, field("What you saw", h("textarea", { name: "note", rows: 2, required: true, maxlength: 4000 })),
        h("div", { class: "row" }, h("button", { class: "button", value: "passed" }, "Passes"), h("button", { class: "button", value: "failed" }, "Fails")))),
      check.output && h("p", { class: "small" }, check.output)];
  }
  return [h("span", { class: `pill ${style}` }, text),
    check.output.trim() && h("details", { "data-key": `output-${review.commit}-${check.name}` }, h("summary", {}, "Output"), h("pre", {}, check.output))];
}

function checksTable(task, review, context) {
  return h("div", { class: "card table-card scroll", "data-scroll": "checks" }, h("table", {},
    h("thead", {}, h("tr", {}, ["Check", "Kind", "Proves", "Gate", "Result", "Took"].map(name => h("th", { scope: "col" }, name)))),
    h("tbody", {}, review.checks.map(check => h("tr", {}, h("th", { scope: "row" }, h("strong", {}, check.name)),
      h("td", {}, checkKind(check), check.command && h("p", { class: "small" }, h("code", {}, check.command))),
      h("td", {}, check.criteria?.length ? check.criteria.join(", ") : "Not linked"),
      h("td", {}, check.required === false ? "Optional" : "Required"), h("td", {}, resultCell(task, check, review, context)),
      h("td", { class: "nowrap" }, checkTime(check)))))));
}

function usage({ attempt, task }, { limits }) {
  const minutes = attempt.finished_at ? (Date.parse(attempt.finished_at) - Date.parse(attempt.created_at)) / 60000 : 0;
  const knownTokens = task.attempts.flatMap(row => [row.input_tokens, row.output_tokens]).filter(value => value != null);
  const tokenTotal = knownTokens.length ? `${knownTokens.reduce((sum, value) => sum + value, 0)}${knownTokens.length < task.attempts.length * 2 ? "+ (some usage unknown)" : ""}` : "Unknown";
  const bar = (name, used, most, text) => h("div", {}, h("p", { class: "row spread" }, h("span", {}, name), h("strong", {}, text)),
    most > 0 && used !== null && h("div", { class: "meter" }, h("i", { style: `width:${Math.min(100, (used / most) * 100)}%` })));
  return h("section", { class: "card", "aria-labelledby": "caps-title" }, h("h3", { id: "caps-title" }, "Caps used"),
    facts([
      ["Attempts", String(task.attempts.length)],
      ["Turns", "Unknown"],
      ["Tokens", tokenTotal],
      ["Review rounds", "Unknown"],
    ]),
    bar("Running time", minutes, limits.minutes, `${duration(attempt.created_at, attempt.finished_at || undefined)} of ${limits.minutes} min`),
    bar("Spend", attempt.dollars, limits.dollars, limits.dollars ? `${money(attempt.dollars)} of ${money(limits.dollars)}` : `${money(attempt.dollars)}, no limit`),
    bar("Automatic retries", attempt.retry, limits.retries, `${attempt.retry} of ${limits.retries}`),
    h("p", { class: "small muted" }, "Compared with the current limits. They are not proof the change works."));
}

export function affectedFiles(review, map) {
  const changed = review.files.map(entry => entry.slice(entry.indexOf(" ") + 1));
  return { changed, ...impact(map.files, changed) };
}

function affectedWork(review, { board, reviewMap }) {
  const data = reviewMap?.commit === review.commit ? reviewMap : null;
  const list = (paths, empty) => paths.length ? h("ul", {}, paths.map(path => h("li", {}, h("code", {}, path)))) : h("p", { class: "muted" }, empty);
  const effect = data?.available && affectedFiles(review, data.map);
  const reached = effect && new Set([...effect.changed, ...effect.direct, ...effect.reached]);
  const running = numberedAttempts(board.tasks).filter(({ attempt }) => active.includes(attempt.status) && attempt.id !== review.attempt);
  return h("section", { class: "card", "aria-labelledby": "affects-title" }, h("h3", { id: "affects-title" }, "What this affects"),
    !effect ? h("p", { class: "muted" }, data?.why || "Reading the candidate's imports…") : [
      h("div", { class: "columns" },
        h("div", {}, h("h4", {}, "Changed in this commit"), list(effect.changed, "No changes")),
        h("div", {}, h("h4", {}, "Uses them directly"), list(effect.direct, "None found")),
        h("div", {}, h("h4", {}, "Reached through those"), list(effect.reached, "None found"))),
      h("h4", {}, "Other work running now"),
      running.length ? h("ul", {}, running.map(({ attempt, task, number }) => {
        const row = data.attempts.find(item => item.attempt === attempt.id);
        const overlap = row?.files.filter(({ path }) => reached.has(path)).map(({ path }) => path) ?? [];
        return h("li", {}, h("a", { href: `#agents/${attempt.id}` }, `#${number} · ${task.title}`), " — ",
          overlap.length ? h("span", { class: "bad" }, `Overlap: ${overlap.join(", ")}`) : row?.files.length ? "No overlap observed" : "No changed files recorded");
      })) : h("p", { class: "muted" }, "No other attempts are running."),
      h("p", { class: "small muted" }, `Imports read at ${shortCommit(review.commit)}. The map may miss links through APIs, databases or settings. ${data.map.cut ? "The map is limited to its first 3,000 readable files. " : ""}This evidence is advisory. `, h("a", { href: "#build/map" }, "See the Code map")),
    ]);
}

function pomonaCard(task, review, { act, fail }) {
  return h("section", { class: "card", "aria-labelledby": "pomona-title" }, h("h3", { id: "pomona-title" }, "Pomona evaluation"),
    h("p", { class: "muted" }, "Advisory scores from the evaluation report. They never decide approval."),
    review.pomona ? facts(review.pomona.metrics.map(({ name, score, status }) => [name, `${score ?? "Unknown"} · ${status}`])) : h("p", {}, "No report imported for this commit."),
    field("Import Pomona report", h("input", { type: "file", accept: ".json,application/json", onchange: async event => {
      try {
        const file = event.target.files[0];
        if (!file || file.size > 900000) throw new Error("Choose a Pomona JSON report under 900 KB.");
        const report = JSON.parse(await file.text());
        await act(url, { action: "pomona", id: task.id, commit: review.commit, report });
      } catch (error) { fail(error); }
    } })));
}

export function diffLines(text) {
  return text.split("\n").map(line => {
    const style = /^(\+\+\+|---)/.test(line) ? "" : line.startsWith("+") ? "add" : line.startsWith("-") ? "cut" : "";
    return h("span", { class: style }, `${line}\n`);
  });
}

function changes(task, review, { local, query, fail, paint }) {
  const loaded = local.diffs?.[review.commit];
  const load = async event => {
    if (!event.target.open || loaded) return;
    try {
      const data = await query(url, { task: task.id, commit: review.commit });
      (local.diffs ??= {})[review.commit] = data;
      paint();
    } catch (failure) {
      fail(failure);
    }
  };
  const { files } = review;
  const tests = review.changed_tests?.files;
  return h("section", { class: "card", "aria-labelledby": "changes-title" },
    h("h3", { id: "changes-title" }, `${files.length} changed ${files.length === 1 ? "file" : "files"}`),
    h("ul", {}, files.map(name => h("li", {}, name))),
    tests?.length > 0 && h("p", { class: "note pink" }, h("strong", {}, "Tests changed too: "), tests.join(", "), ". Check that none was weakened."),
    h("details", { "data-key": `diff-${review.commit}`, ontoggle: load }, h("summary", {}, "View full diff"),
      loaded ? h("pre", { class: "diff", "data-scroll": "diff", tabindex: 0 }, diffLines(loaded.diff)) : h("p", {}, "Loading the diff"),
      loaded?.cut && h("p", {}, "The diff is too long to show in full. Open the worktree to see the rest.")));
}

export function prototypeCard(task, review, { act }) {
  const { prototype } = review;
  const key = `open-${review.commit}`;
  const send = (action, launch) => act(url, { action, id: task.id, commit: review.commit, launch }, key);
  return h("section", { class: "card", id: "prototype", "aria-labelledby": "prototype-title" },
    h("h3", { id: "prototype-title" }, "Open the prototype"),
    !mergeable(review) && h("p", { class: "note pink" }, "Unchecked. Its required checks have not all passed."),
    h("form", { class: "form", "data-key": key, onsubmit: event => {
      event.preventDefault();
      send("open", event.target.elements.launch.value);
    } },
    field("Command", h("input", { name: "launch", value: review.launch, required: true, maxlength: 500 }), `Runs as you in a fresh copy of ${shortCommit(review.commit)}, without a shell.`),
    h("div", { class: "row" }, h("button", { class: "button" }, prototype?.running ? "Restart prototype" : "Open prototype"),
      prototype && h("button", { class: "button", type: "button", onclick: () => send("stop") }, prototype.running ? "Stop prototype" : "Clear"))),
    prototype && [
      h("p", { role: "status" }, prototype.running ? "Running. " : `Ended with exit code ${prototype.exit}. `,
        prototype.url && webLink(prototype.url, `Open ${prototype.url}`, { target: "_blank" })),
      prototype.output && h("pre", { "data-scroll": "prototype" }, prototype.output),
    ]);
}

function sendBack(task, review, { act, runner }) {
  const key = `changes-${review.commit}`;
  return h("details", { class: "card", "data-key": `open-${key}` }, h("summary", {}, h("strong", {}, "Request changes")),
    h("form", { class: "form", "data-key": key, onsubmit: event => {
      event.preventDefault();
      act(url, { action: "changes", id: task.id, commit: review.commit, attempt: review.attempt, runner,
        changes: event.target.elements.changes.value }, key);
    } },
    field("What should change?", h("textarea", { name: "changes", rows: 3, required: true, maxlength: 4000 }),
      "A new attempt starts from this commit with your note and the output of any failed check."),
    h("button", { class: "primary", disabled: !runner }, "Start a new attempt")));
}

export function selectedCandidate(board, route) {
  const candidates = (board?.tasks ?? []).filter(task => board.reviews[task.id]);
  const open = candidates.filter(({ done }) => !done);
  return candidates.find(({ id }) => id === route[1]) ?? open[0] ?? candidates[0];
}

export function earlierResult(attempt, checks) {
  if (!attempt.result?.commit) {
    const failure = attempt.events?.findLast(([kind]) => ["failed", "stopped", "needs_input"].includes(kind));
    return failure?.[1] || attempt.status.replaceAll("_", " ");
  }
  if (!checks?.length) return "No check results recorded for the current check set.";
  const required = checks.filter(check => check.required !== false);
  const failed = required.filter(({ status }) => status === "failed");
  return failed.length ? `Blocked: ${failed.map(({ name }) => name).join(", ")} failed.` : checkSummary({ checks });
}

export function mergeView(context) {
  const { board, route, act } = context;
  const candidates = (board?.tasks ?? []).filter(task => board.reviews[task.id]);
  const task = selectedCandidate(board, route);
  if (!task) {
    return { title: "Ready to merge", body: [emptyState("Nothing to merge yet", "When an attempt leaves changes, review them here.",
      h("a", { class: "primary", href: "#roadmap" }, "Open the roadmap"))] };
  }
  const review = board.reviews[task.id];
  const row = numberedAttempts(board.tasks).find(({ attempt }) => attempt.id === review.attempt);
  const { result } = row.attempt;
  const short = shortCommit(review.commit);
  const ready = mergeable(review) && !review.busy;
  const pull = task.github_links.find(({ kind }) => kind === "pull");
  const commands = task.checks.some(check => check.command && check.approved);
  const failed = review.checks.some(check => check.required !== false && check.status === "failed");
  // A manual Done leaves the candidate unapproved, so it still says so.
  const state = review.approved ? "Merged" : ready ? "Ready to merge" : failed ? "Not ready to merge" : "Not checked yet";
  const earlier = numberedAttempts(board.tasks).filter(row => row.task.id === task.id && row.attempt.id !== review.attempt);
  const claims = row.attempt.events.filter(([kind, message]) => kind === "progress" && message).slice(-3);
  return {
    title: `${state}: ${short}`,
    lead: `${task.title} · attempt ${row.number}. ${ready ? "Every required check passed on this exact commit." : "Checks count only for this exact commit."}`,
    tabs: candidates.length > 1 && h("nav", { class: "tabs", "aria-label": "Candidates" }, candidates.map(each =>
      h("a", { href: `#merge/${each.id}`, "aria-current": each === task && "page" }, each.title))),
    body: [
      review.busy && h("p", { class: "note", role: "status" }, review.busy === "checking" ? `Running the required checks on ${short}.` : `Combining ${short} with the approved work and running every check again.`),
      review.error && h("p", { class: "alert-box", role: "alert" }, review.error),
      checkApproval(context, task),
      h("div", { class: "row" },
        !review.approved && !task.done && h("button", { class: ready ? "primary" : "button", type: "button", disabled: !ready, onclick: () => confirmMerge(task, review, context) }, "Approve and merge"),
        !review.approved && h("button", { class: ready ? "button" : "primary", type: "button", disabled: Boolean(review.busy) || !commands,
          onclick: () => act(url, { action: "check", id: task.id, commit: review.commit }) }, review.checks.some(({ output }) => output) ? "Run checks again" : "Run checks"),
        editorLink(row.attempt.worktree),
        pull ? webLink(pull.url, `Open PR #${pull.url.split("/").at(-1)}`, { class: "button" })
          : h("button", { class: "button", type: "button", "aria-label": `Push ${result.branch} to GitHub and open a draft pull request`,
            onclick: () => act("/api/attempts", { action: "publish", attempt: review.attempt, commit: review.commit }) }, "Push and open draft PR")),
      h("div", { class: "columns" },
        h("section", { class: "card", "aria-labelledby": "claims-title" }, h("h3", { id: "claims-title" }, "Agent claims"),
          h("p", { class: "muted" }, "What the agent says it did. Not proof on its own."),
          claims.length ? h("ul", {}, claims.map(([, message]) => h("li", {}, message))) : h("p", {}, "The runner reported no summary.")),
        h("section", { class: "card", "aria-labelledby": "results-title" }, h("h3", { id: "results-title" }, "Test results"),
          h("p", { class: failed ? "bad" : ready ? "good" : "" }, h("strong", {}, checkSummary(review))),
          ready && h("div", { style: "width: 90px" }, logo({ one: true }))),
        pomonaCard(task, review, context), usage(row, board)),
      h("h2", {}, "Acceptance checks"),
      review.checks.length ? checksTable(task, review, context)
        : h("p", { class: "note pink" }, "This task has no required check, so it cannot merge. ", h("a", { href: `#roadmap/${task.id}` }, "Add one to the task")),
      affectedWork(review, context),
      h("div", { class: "columns" }, changes(task, review, context), prototypeCard(task, review, context)),
      !task.done && !review.busy && sendBack(task, review, context),
      earlier.length > 0 && h("section", { class: "card" }, h("h3", {}, `Earlier attempts on ${task.title}`),
        facts(earlier.map(({ attempt, number }) => [
          attempt.result?.commit ? `${shortCommit(attempt.result.commit)} · #${number}` : `Attempt #${number}`,
          [h("p", {}, earlierResult(attempt, review.earlier_checks?.[attempt.id])), h("a", { href: `#agents/${attempt.id}` }, "Open its attempt")],
        ]))),
    ],
  };
}
