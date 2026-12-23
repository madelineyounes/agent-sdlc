import { editorLink, trace } from "./agents.mjs";
import { coordinatorRequest } from "./api.mjs";
import { field, h, webLink } from "./dom.mjs";
import { fileName, focus, impact, layers, usersOf } from "./codemap.mjs";
import { mergeable, money, numberedAttempts, shortCommit } from "./format.mjs";
import { diffLines } from "./merge.mjs";
import { projectTotals } from "./overview.mjs";
import { emptyState, svg } from "./shell.mjs";
import { breakdown, estimate, history } from "./timeline.mjs";

const wide = 170;
const tall = 58;
const across = 205;
const down = 86;

function tabs(current, ready) {
  return h("nav", { class: "tabs", "aria-label": "Build views" },
    h("a", { href: "#build", "aria-current": current === "live" && "page" }, "Live build"),
    h("a", { href: "#build/map", "aria-current": current === "map" && "page" }, "Code map"),
    h("a", { href: "#merge" }, `Ready to merge${ready ? ` · ${ready}` : ""}`));
}

function numbers(board) {
  return new Map(numberedAttempts(board.tasks).map(({ attempt, number }) => [attempt.id, number]));
}

function overlapNotes(build, board) {
  const number = numbers(board);
  return build.overlaps.map(({ path, attempts }) => h("p", { class: "note pink", role: "status" },
    h("strong", {}, `${attempts.map(id => `#${number.get(id)}`).join(" and ")} are both changing ${path}. `),
    "Whichever merges second may conflict, or undo the other's work."));
}

async function send(context, body) {
  context.say("Saving");
  try {
    context.build = await coordinatorRequest("/api/build", { project: context.project.id, revision: context.board.spec.number, ...body });
    context.say("Saved");
    context.paint();
  } catch (error) {
    context.fail(error);
  }
}

export function embeddedPreviewUrl(value, ownOrigin) {
  try {
    const url = new URL(value);
    if (!["http:", "https:"].includes(url.protocol) || !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
      || url.username || url.password || url.port === new URL(ownOrigin).port) return "";
    return url.href;
  } catch { return ""; }
}

export function buildSummary(board) {
  const totals = projectTotals(board.tasks);
  const past = history(board.tasks);
  const { rows, total } = breakdown(board.tasks, estimate(past.minutes), estimate(past.dollars));
  const checks = Object.values(board.reviews).flatMap(review => review.checks.filter(check => check.required !== false));
  return { done: board.tasks.filter(task => task.done).length, tasks: board.tasks.length, passed: checks.filter(check => check.status === "passed").length,
    checks: checks.length, spend: totals.dollars, unmeasured: totals.unmeasured, remaining: rows.length ? total.dollars : { low: 0, high: 0 } };
}

function summary(board) {
  const totals = buildSummary(board);
  const stat = (label, value, text) => h("div", { class: "card stat" }, h("p", { class: "small muted" }, label), h("p", { class: "figure" }, value), text && h("p", { class: "small muted" }, text));
  return h("section", { class: "stats", "aria-label": "Build summary" }, stat("Tasks done", `${totals.done} of ${totals.tasks}`),
    stat("Required checks passed", `${totals.passed} of ${totals.checks}`, "Current candidates"),
    stat("Measured spend", money(totals.spend), totals.unmeasured ? `${totals.unmeasured} attempts did not report cost` : ""),
    stat("Estimated total spend", totals.remaining && !totals.unmeasured ? `${money(totals.spend + totals.remaining.low)} to ${money(totals.spend + totals.remaining.high)}` : "Unknown",
      totals.remaining ? `Remaining estimate ${money(totals.remaining.low)} to ${money(totals.remaining.high)}` : "From Timeline history"));
}

function preview(row, candidate, context) {
  const { build, board, local } = context;
  const review = candidate ? board.reviews[candidate.id] : board.reviews[row.task.id];
  const running = candidate ? review.prototype : build.previews[row.attempt.id];
  const checked = Boolean(candidate && mergeable(review));
  const launch = local.previewCommand ?? review?.launch ?? Object.values(board.reviews).find(each => each.launch)?.launch ?? "";
  const run = (action, launch) => candidate
    ? context.act("/api/reviews", { action: action === "preview" ? "open" : action, id: candidate.id, commit: review.commit, launch })
    : send(context, { action, attempt: row.attempt.id, launch });
  const device = local.previewDevice ?? "desktop";
  const address = running?.running && embeddedPreviewUrl(running.url, location.origin);
  return h("section", { class: "card stack", "aria-labelledby": "preview-title" },
    h("div", { class: "row spread" }, h("h2", { id: "preview-title" }, "Live preview"),
      h("span", { class: `pill ${checked ? "pass" : "wait"}` }, checked ? "Checks passed" : "Unchecked")),
    h("p", { class: "small" }, checked ? `Required checks passed on commit ${shortCommit(review.commit)}.`
      : `This runs attempt #${row.number}'s work as it is written. It is unchecked until the attempt finishes and its required checks pass.`),
    h("form", { class: "form", "data-key": `preview-${candidate?.id ?? row.attempt.id}`, onsubmit: event => {
      event.preventDefault();
      local.previewCommand = event.target.elements.launch.value;
      run("preview", local.previewCommand);
    } },
    field("Command", h("input", { name: "launch", value: launch, required: true, maxlength: 500 }),
      candidate ? "Runs from the checked candidate commit in a fresh worktree." : "Runs as you in the attempt's worktree, apart from Arachne, without a shell."),
    h("div", { class: "row" }, h("button", { class: "button" }, running?.running ? "Restart preview" : "Start preview"),
      running && h("button", { class: "button", type: "button", onclick: () => run("stop") },
        running.running ? "Stop preview" : "Clear"))),
    running && [
      h("p", { role: "status" }, running.running ? "Running. " : `Ended with exit code ${running.exit}. `,
        running.url && webLink(running.url, `Open ${running.url}`, { target: "_blank" })),
      address && [h("div", { class: "segments", role: "group", "aria-label": "Preview size" }, ["desktop", "phone"].map(size => h("button", { type: "button", "aria-pressed": String(device === size), onclick: () => { local.previewDevice = size; context.paint(); } }, size === "desktop" ? "Desktop" : "Phone"))),
        h("div", { class: "build-preview-window", "data-scroll": "preview-viewport" },
          h("iframe", { class: `build-preview preview-${device}`, title: "Prototype preview", src: address, "data-preview-key": candidate?.id ?? row.attempt.id, sandbox: "allow-scripts allow-forms", referrerpolicy: "no-referrer" }))],
      running.output && h("pre", { "data-scroll": "live-preview" }, running.output),
    ]);
}

function diffFor(diff, path) {
  if (!path) return diff;
  const start = diff.indexOf(`diff --git a/${path} b/${path}\n`);
  if (start < 0) return "";
  const end = diff.indexOf("\ndiff --git ", start + 1);
  return diff.slice(start, end < 0 ? undefined : end + 1);
}

function writing(row, live, context) {
  const { local } = context;
  const chosen = live.files.some(({ path }) => path === local.buildFile) ? local.buildFile : "";
  const pick = path => () => { local.buildFile = path; context.paint(); };
  const shown = diffFor(live.diff, chosen);
  return h("section", { class: "card stack", "aria-labelledby": "writing-title" },
    h("div", { class: "row spread" }, h("h2", { id: "writing-title" }, "What the agent is writing"),
      row.attempt.worktree && editorLink(row.attempt.worktree, "Open worktree in VS Code")),
    live.files.length ? h("div", { class: "split" },
      h("ul", { class: "plain", "aria-label": "Changed files" },
        h("li", {}, h("button", { class: "pick", type: "button", "aria-pressed": String(!chosen), onclick: pick("") }, "All files")),
        live.files.map(file => h("li", {}, h("button", { class: "pick", type: "button", "aria-pressed": String(file.path === chosen), onclick: pick(file.path) },
          h("strong", {}, file.path),
          h("span", { class: "small" }, file.status === "deleted" ? "Deleted"
            : `${file.status === "added" ? "New · " : ""}${file.added ?? "?"} added, ${file.removed ?? "?"} removed`))))),
      h("div", { class: "stack" },
        shown ? h("pre", { class: "diff", "data-scroll": "live-diff", tabindex: 0, "aria-label": `Diff of ${chosen || "all files"}` }, diffLines(shown))
          : h("p", { class: "muted" }, "No text changes to show for this file."),
        live.cut && h("p", { class: "small" }, "The diff is too long to show in full. Open the worktree to see the rest.")))
      : h("p", { class: "muted" }, "No files changed yet."),
    h("h3", {}, "Activity"), trace(row.attempt));
}

function liveBuild(context, view) {
  const { board, build, route } = context;
  const rows = numberedAttempts(board.tasks).filter(({ attempt }) => build.attempts.some(live => live.attempt === attempt.id));
  const candidates = board.tasks.filter(task => !task.done && board.reviews[task.id] && mergeable(board.reviews[task.id]));
  if (!rows.length && !candidates.length) {
    return { ...view, body: [summary(board), emptyState("Nothing is being written right now", "Start a ready task and you can watch its files change here.",
      h("a", { class: "primary", href: "#roadmap" }, "Open the roadmap"), h("a", { class: "button", href: "#build/map" }, "Open the Code map"))] };
  }
  const row = rows.find(({ attempt }) => attempt.id === route[1]) ?? rows.at(-1);
  const live = row && build.attempts.find(({ attempt }) => attempt === row.attempt.id);
  const candidate = candidates.find(task => task.id === context.local.previewSource) ?? (!row ? candidates[0] : null);
  return { ...view, body: [
    summary(board),
    overlapNotes(build, board),
    rows.length > 1 && h("nav", { class: "tabs", "aria-label": "Running attempts" }, rows.map(each =>
      h("a", { href: `#build/${each.attempt.id}`, "aria-current": each === row && "page" }, `#${each.number} · ${each.task.title}`))),
    (candidates.length > 0) && field("Preview source", h("select", { onchange: event => { context.local.previewSource = event.target.value; context.paint(); } },
      row && h("option", { value: "", selected: !candidate }, "Live worktree"), candidates.map(task => h("option", { value: task.id, selected: candidate === task }, `${task.title} · checked ${shortCommit(board.reviews[task.id].commit)}`)))),
    h("div", { class: "columns build" }, preview(row, candidate, context), row && writing(row, live, context)),
  ] };
}

function stateText(file, board, number) {
  const title = id => board.tasks.find(task => task.id === id)?.title ?? "a task";
  const who = file.attempts.map(id => `#${number.get(id)}`).join(", ");
  if (file.state === "editing") return `editing · ${who}`;
  if (file.state === "new") return `new · ${who}`;
  if (file.state === "paused") return `paused · ${who}`;
  if (file.state === "service") return "Referenced service";
  if (file.state === "review") return "Candidate file";
  if (file.state === "planned") return `planned · ${file.planned.map(title).join(", ")}`;
  return file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "top folder";
}

function mapGraph(files, selected, effect, board, number) {
  const places = new Map();
  layers(files).forEach((column, x) => column.forEach((file, y) => places.set(file.path, [x * across, y * down])));
  const width = Math.max(0, ...[...places.values()].map(([x]) => x)) + wide;
  const height = Math.max(0, ...[...places.values()].map(([, y]) => y)) + tall;
  const lines = files.flatMap(file => file.uses.filter(used => places.has(used)).map(used => {
    const [fromX, fromY] = places.get(file.path);
    const [toX, toY] = places.get(used);
    const [start, end] = [fromY + tall / 2, toY + tall / 2];
    const bend = toX > fromX ? toX - 25 : fromX + wide + 15;
    return svg("path", { d: `M${fromX + wide} ${start}H${bend}V${end}H${toX > fromX ? toX - 3 : toX + wide + 3}`, fill: "none", stroke: "currentColor",
      "stroke-width": 1.5, "marker-end": "url(#file-arrow)" });
  }));
  const arrow = svg("marker", { id: "file-arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto" },
    svg("path", { d: "M0 0L10 5L0 10Z", fill: "currentColor" }));
  const reach = path => path === selected ? "self" : effect.direct.includes(path) ? "direct" : effect.reached.includes(path) ? "reached" : "";
  return h("div", { class: "scroll", "data-scroll": "code-map" },
    h("div", { class: "graph code-map", style: `width:${width + 6}px;height:${height + 6}px;margin:4px` },
      svg("svg", { width, height, "aria-hidden": "true" }, arrow, ...lines),
      files.map(file => {
        const [x, y] = places.get(file.path);
        return h("a", { class: "node", href: `#build/map/${encodeURIComponent(file.path)}`, title: file.path,
          "data-file": file.state, "data-reach": reach(file.path), style: `left:${x}px;top:${y}px`,
          "aria-current": file.path === selected && "true" },
        h("strong", {}, file.state === "service" ? file.path.slice(8) : fileName(file.path)), h("span", {}, stateText(file, board, number)));
      })));
}

function affects(file, files, effect, context, number) {
  const { board, build } = context;
  const title = id => board.tasks.find(task => task.id === id)?.title;
  const relying = build.attempts.filter(live => live.files.some(({ path }) => path !== file.path
    && (effect.direct.includes(path) || effect.reached.includes(path))));
  const others = file.attempts.length > 1;
  const relevant = Object.entries(board.reviews).filter(([, review]) => review.files.some(entry => entry.slice(entry.indexOf(" ") + 1) === file.path));
  const list = paths => paths.length ? h("ul", { class: "plain" }, paths.map(path => h("li", {},
    h("a", { href: `#build/map/${encodeURIComponent(path)}` }, h("code", {}, path))))) : h("p", { class: "muted" }, "None found");
  return h("aside", { class: "card stack", "aria-labelledby": "affects-title" },
    h("p", { class: "muted" }, "If you change"),
    h("h2", { id: "affects-title" }, h("code", {}, file.path)),
    h("h3", {}, "Uses it directly"), list(effect.direct),
    h("h3", {}, "Reached through those"), list(effect.reached),
    h("h3", {}, "Comes from"), h("p", {}, file.from.map(title).filter(Boolean).join(", ") || "Work from before Arachne, or not recorded"),
    h("h3", {}, "Candidate check results"), relevant.length ? relevant.map(([task, review]) => h("div", {},
      h("a", { href: `#merge/${task}` }, `${title(task)} · ${shortCommit(review.commit)}`),
      h("ul", {}, review.checks.map(check => h("li", {}, `${check.name} · ${check.status}`))))) : h("p", { class: "muted" }, "No candidate checks recorded for this file."),
    h("p", { class: "small muted" }, "Checks apply to the candidate commit that changed this file."),
    others && h("p", { class: "note pink" }, `${file.attempts.map(id => `#${number.get(id)}`).join(" and ")} are ${file.attempts.length === 2 ? "both" : "all"} changing this file.`),
    relying.length > 0 && h("p", { class: "note pink" },
      `${relying.map(live => `#${number.get(live.attempt)}`).join(" and ")} ${relying.length === 1 ? "is" : "are"} working on code that relies on this. A change here could break that work.`),
    h("p", { class: "small muted" }, `Used by ${usersOf(files).get(file.path)?.length ?? 0} files in all.`));
}

function codeMap(context, view) {
  const { board, build, route } = context;
  const { files, unread, cut } = build.map;
  if (!files.length) {
    return { ...view, body: [emptyState("No Python or JavaScript files yet", `The Code map reads imports in Python and JavaScript files from ${build.label}.`,
      h("a", { class: "button", href: "#build" }, "Open Live build"))] };
  }
  const number = numbers(board);
  const selected = route[2] ? decodeURIComponent(route.slice(2).join("/")) : "";
  const file = files.find(({ path }) => path === selected);
  const shown = focus(files, file?.path);
  const effect = file ? impact(files, file.path) : { direct: [], reached: [] };
  const users = usersOf(files);
  return { ...view, body: [
    overlapNotes(build, board),
    h("div", { class: "row spread" }, h("h2", {}, "Code dependencies"),
      h("ul", { class: "plain row legend", "aria-label": "Key" },
        h("li", { "data-file": "editing" }, "Being edited"), h("li", { "data-file": "new" }, "New"), h("li", { "data-file": "paused" }, "Paused"), h("li", { "data-file": "planned" }, "Planned"), h("li", { "data-file": "review" }, "Candidate file"), h("li", { "data-file": "service" }, "Referenced service"),
        file && [h("li", { "data-reach": "direct" }, "Uses it directly"), h("li", { "data-reach": "reached" }, "Reached through those")])),
    h("p", { class: "small" }, `Showing ${shown.length} of ${files.length} files from ${build.label}. Pick a file to see what a change to it could reach.`),
    h("div", { class: file ? "split map-split" : "" }, mapGraph(shown, file?.path, effect, board, number),
      file && affects(file, files, effect, context, number)),
    h("details", { class: "card", "data-key": "code-map-list" }, h("summary", {}, "View as a list"),
      h("div", { class: "scroll", "data-scroll": "code-map-list" }, h("table", {},
        h("thead", {}, h("tr", {}, ["File", "State", "Uses", "Used by"].map(name => h("th", { scope: "col" }, name)))),
        h("tbody", {}, files.map(each => h("tr", {},
          h("th", { scope: "row" }, h("a", { href: `#build/map/${encodeURIComponent(each.path)}` }, each.path)),
          h("td", {}, each.state ? stateText(each, board, number) : ""),
          h("td", {}, each.uses.join(", ")),
          h("td", {}, (users.get(each.path) ?? []).join(", "))
        )))))),
    h("p", { class: "small" }, "Arrows point from a file to what it uses, so a change travels back along them. ",
      "Read from imports and literal HTTP addresses in Python and JavaScript files. Service references indicate a host in the source, not an observed connection. Other links may be missing. ",
      unread ? `${unread} other ${unread === 1 ? "file is" : "files are"} not read. ` : "",
      cut ? "The project has more files than the map reads, so some are left out." : ""),
  ] };
}

export function buildView(context) {
  const { board, build, route } = context;
  const ready = Object.values(board?.reviews ?? {}).filter(mergeable).length;
  const current = route[1] === "map" ? "map" : "live";
  const view = { title: "Build", mat: current === "map", tabs: tabs(current, ready),
    lead: current === "live" ? "See what is being built, as it is built. Live work is unchecked until its required checks pass."
      : "How the code fits together, and where agents are working right now." };
  if (!board) {
    return { ...view, body: [emptyState("Approve a spec first", "Build shows work once tasks are running.", h("a", { class: "primary", href: "#roadmap" }, "Open the roadmap"))] };
  }
  if (!build) return { ...view, body: [h("p", { role: "status" }, "Reading the code")] };
  if (!build.available) {
    return { ...view, body: [current === "live" && summary(board), emptyState("Arachne can't read the code yet", build.why, h("a", { class: "primary", href: "#settings" }, "Open Settings"))] };
  }
  view.note = `From ${build.label} · ${build.map.files.length} files`;
  return current === "map" ? codeMap(context, view) : liveBuild(context, view);
}
