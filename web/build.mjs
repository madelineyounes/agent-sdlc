import { editorLink, trace } from "./agents.mjs";
import { coordinatorRequest } from "./api.mjs";
import { field, h, webLink } from "./dom.mjs";
import { fileName, focus, impact, layers, usersOf } from "./codemap.mjs";
import { mergeable, numberedAttempts } from "./format.mjs";
import { diffLines } from "./merge.mjs";
import { emptyState, svg } from "./shell.mjs";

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

function preview(row, context) {
  const { build, board, local } = context;
  const running = build.previews[row.attempt.id];
  const review = board.reviews[row.task.id];
  const checked = review?.attempt === row.attempt.id && mergeable(review);
  const launch = local.previewCommand ?? review?.launch ?? Object.values(board.reviews).find(each => each.launch)?.launch ?? "";
  return h("section", { class: "card stack", "aria-labelledby": "preview-title" },
    h("div", { class: "row spread" }, h("h2", { id: "preview-title" }, "Live preview"),
      h("span", { class: `pill ${checked ? "pass" : "wait"}` }, checked ? "Checks passed" : "Unchecked")),
    h("p", { class: "small" }, checked ? "Its required checks passed."
      : `This runs attempt #${row.number}'s work as it is written. It is unchecked until the attempt finishes and its required checks pass.`),
    h("form", { class: "form", onsubmit: event => {
      event.preventDefault();
      local.previewCommand = event.target.elements.launch.value;
      send(context, { action: "preview", attempt: row.attempt.id, launch: local.previewCommand });
    } },
    field("Command", h("input", { name: "launch", value: launch, required: true, maxlength: 500 }),
      "Runs as you in the attempt's worktree, apart from Arachne, without a shell."),
    h("div", { class: "row" }, h("button", { class: "button" }, running?.running ? "Restart preview" : "Start preview"),
      running && h("button", { class: "button", type: "button", onclick: () => send(context, { action: "stop", attempt: row.attempt.id }) },
        running.running ? "Stop preview" : "Clear"))),
    running && [
      h("p", { role: "status" }, running.running ? "Running. " : `Ended with exit code ${running.exit}. `,
        running.url && webLink(running.url, `Open ${running.url}`, { target: "_blank" })),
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
  if (!rows.length) {
    return { ...view, body: [emptyState("Nothing is being written right now", "Start a ready task and you can watch its files change here.",
      h("a", { class: "primary", href: "#roadmap" }, "Open the roadmap"), h("a", { class: "button", href: "#build/map" }, "Open the Code map"))] };
  }
  const row = rows.find(({ attempt }) => attempt.id === route[1]) ?? rows.at(-1);
  const live = build.attempts.find(({ attempt }) => attempt === row.attempt.id);
  return { ...view, body: [
    overlapNotes(build, board),
    rows.length > 1 && h("nav", { class: "tabs", "aria-label": "Running attempts" }, rows.map(each =>
      h("a", { href: `#build/${each.attempt.id}`, "aria-current": each === row && "page" }, `#${each.number} · ${each.task.title}`))),
    h("div", { class: "columns build" }, preview(row, context), writing(row, live, context)),
  ] };
}

function stateText(file, board, number) {
  const title = id => board.tasks.find(task => task.id === id)?.title ?? "a task";
  const who = file.attempts.map(id => `#${number.get(id)}`).join(", ");
  if (file.state === "editing") return `editing · ${who}`;
  if (file.state === "new") return `new · ${who}`;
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
        h("strong", {}, fileName(file.path)), h("span", {}, stateText(file, board, number)));
      })));
}

function affects(file, files, effect, context, number) {
  const { board, build } = context;
  const title = id => board.tasks.find(task => task.id === id)?.title;
  const relying = build.attempts.filter(live => live.files.some(({ path }) => path !== file.path
    && (effect.direct.includes(path) || effect.reached.includes(path))));
  const others = file.attempts.length > 1;
  const list = paths => paths.length ? h("ul", { class: "plain" }, paths.map(path => h("li", {},
    h("a", { href: `#build/map/${encodeURIComponent(path)}` }, h("code", {}, path))))) : h("p", { class: "muted" }, "None found");
  return h("aside", { class: "card stack", "aria-labelledby": "affects-title" },
    h("p", { class: "muted" }, "If you change"),
    h("h2", { id: "affects-title" }, h("code", {}, file.path)),
    h("h3", {}, "Uses it directly"), list(effect.direct),
    h("h3", {}, "Reached through those"), list(effect.reached),
    h("h3", {}, "Comes from"), h("p", {}, file.from.map(title).filter(Boolean).join(", ") || "Work from before Arachne, or not recorded"),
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
        h("li", { "data-file": "editing" }, "Being edited"), h("li", { "data-file": "new" }, "New"), h("li", { "data-file": "planned" }, "Planned"),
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
      "Read from imports in Python and JavaScript files, which can miss links through an API, database, or settings. ",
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
    return { ...view, body: [emptyState("Arachne can't read the code yet", build.why, h("a", { class: "primary", href: "#settings" }, "Open Settings"))] };
  }
  view.note = `From ${build.label} · ${build.map.files.length} files`;
  return current === "map" ? codeMap(context, view) : liveBuild(context, view);
}
