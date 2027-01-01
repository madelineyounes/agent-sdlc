import assert from "node:assert/strict";
import { test } from "node:test";
import { buildSummary, embeddedPreviewUrl } from "../web/build.mjs";
import { explainChoice } from "../web/learn.mjs";
import { fileName, focus, impact, layers, usersOf } from "../web/codemap.mjs";
import { checkSummary, checkTime, duration, formatChecks, graphColumns, mergeable, money, numberedAttempts, parseChecks, parseTags, repoSlug, waitingOn } from "../web/format.mjs";
import { filterLibrary } from "../web/library.mjs";
import { configuredRoutes, median, routeHealth, routeKey, routeLabel, sharedTasks, togglePaused, verified } from "../web/health.mjs";
import { markdownBlocks } from "../web/markdown.mjs";
import { hoursText, needLink, projectEstimates, projectTotals, recentActivity } from "../web/overview.mjs";
import { addRoute, effectiveRoutes, hostChoice, moveRoute, removeRoute, routeText, serverFor, setLocalOnly, withModel, withoutModel } from "../web/routes.mjs";
import { projectEditorUrl } from "../web/shell.mjs";
import { siteName, topicGroups, usedIn } from "../web/sources.mjs";
import { compareCriteria, criteriaRows } from "../web/spec.mjs";
import { contrast, frameGroups, frameId, framePosition, moveFrame, onColour, parseLines, photoTheme, readability, reorderFrame } from "../web/uispec.mjs";
import { breakdown, ENOUGH, estimate, history, minutesText, schedule, ticks, waitingCost } from "../web/timeline.mjs";

test("build embeds only a separate loopback preview and summarizes actual checks", () => {
  const origin = "http://127.0.0.1:8000";
  assert.equal(embeddedPreviewUrl("http://127.0.0.1:9000/", origin), "http://127.0.0.1:9000/");
  assert.equal(embeddedPreviewUrl("http://localhost:8000/", origin), "");
  assert.equal(embeddedPreviewUrl("https://example.com", origin), "");
  const board = { tasks: [{ done: true, attempts: [{ status: "succeeded", dollars: 2 }] }], reviews: { t: { checks: [{ status: "passed" }, { status: "failed", required: false }] } } };
  assert.deepEqual(buildSummary(board), { done: 1, tasks: 1, passed: 1, checks: 1, spend: 2, unmeasured: 0, remaining: { low: 0, high: 0 } });
});

test("required checks keep commands that contain colons", () => {
  const text = "Unit tests: python -m unittest\nDocs: curl http://localhost: 80\nDesign review";
  const checks = parseChecks(`\n ${text}\n`);
  assert.deepEqual(checks[1], { name: "Docs", command: "curl http://localhost: 80" });
  assert.deepEqual(checks[2], { name: "Design review", command: "" });
  assert.equal(formatChecks(checks), text);
});

test("a question lists every unfinished task that waits on it", () => {
  const task = (id, prerequisites, done = false) => ({ id, prerequisites, done });
  const tasks = [task("c", ["b"]), task("a", []), task("b", ["a"]), task("d", []), task("e", ["a"], true)];
  assert.deepEqual(waitingOn(tasks, "a").map(({ id }) => id), ["c", "b"]);
});

test("a reason is inferred only when no decision or confirmation explains the commit", () => {
  const criteria = { "AC-1": "It opens." };
  const attempt = { result: { outcome: "candidate", commit: "new" }, decision: null };
  const task = { title: "Open", goal: "", criteria: ["AC-1", "AC-9"], approved_commit: "", reasons: [], attempts: [attempt] };
  assert.equal(explainChoice({ ...task, attempts: [] }, criteria), null);
  assert.equal(explainChoice(task, criteria).inferred, "AC-1: It opens.");
  assert.equal(explainChoice({ ...task, goal: "Open fast" }, criteria).inferred, "Open fast");
  assert.equal(explainChoice({ ...task, approved_commit: "old" }, criteria).commit, "old");

  const reasons = [["old", "Because."]];
  assert.equal(explainChoice({ ...task, reasons }, criteria).inferred, "AC-1: It opens.");
  assert.equal(explainChoice({ ...task, reasons, approved_commit: "old" }, criteria).inferred, null);
  const asked = answer => ({ ...task, attempts: [{ ...attempt, decision: { answer } }] });
  assert.equal(explainChoice(asked(""), criteria).inferred, "AC-1: It opens.");
  assert.equal(explainChoice(asked("Blue"), criteria).inferred, null);
});

test("tags keep their first spelling and drop repeats", () => {
  assert.deepEqual(parseTags(" UI, ui ,, Data"), ["UI", "Data"]);
});

test("attempts are numbered in the order they started and listed newest first", () => {
  const task = (id, ...times) => ({ id, attempts: times.map(created_at => ({ created_at })) });
  const rows = numberedAttempts([task("a", "2026-01-03", "2026-01-01"), task("b", "2026-01-02")]);
  assert.deepEqual(rows.map(row => [row.number, row.task.id]), [[3, "a"], [2, "b"], [1, "a"]]);
});

test("a candidate merges only when every required check passed", () => {
  const review = (...statuses) => ({ checks: statuses.map(status => ({ status })) });
  assert.equal(mergeable(review()), false);
  assert.equal(mergeable(review("passed", "missing")), false);
  assert.equal(mergeable(review("passed", "passed")), true);
  assert.equal(checkSummary(review()), "No required check yet");
  assert.equal(checkSummary(review("passed", "failed")), "1 of 2 required checks failed");
  assert.equal(checkSummary(review("passed", "missing")), "1 of 2 required checks passed");
  const optional = { status: "failed", required: false };
  assert.equal(mergeable({ checks: [{ status: "passed" }, optional] }), true);
  assert.equal(mergeable({ checks: [optional] }), false);
  assert.equal(checkSummary({ checks: [{ status: "passed" }, optional] }), "1 of 1 required checks passed");
});

test("unknown cost is never shown as zero", () => {
  assert.equal(money(null), "Unknown");
  assert.equal(money(0), "$0.00");
  assert.equal(money(0.0123), "$0.0123");
});

test("times read as minutes, then hours", () => {
  const start = "2026-01-01T00:00:00Z";
  assert.equal(duration(start, "2026-01-01T00:00:10Z"), "under a minute");
  assert.equal(duration(start, "2026-01-01T00:05:00Z"), "5 min");
  assert.equal(duration(start, "2026-01-01T02:05:00Z"), "2 h 5 min");
});

test("the graph places a task after its last prerequisite", () => {
  const task = (id, ...prerequisites) => ({ id, prerequisites });
  const columns = graphColumns([task("c", "a", "b"), task("b", "a"), task("a"), task("d", "gone")]);
  assert.deepEqual(columns.map(column => column.map(({ id }) => id)), [["a", "d"], ["b"], ["c"]]);
});

test("planning documents are split into headings, steps, tables, and code", () => {
  const blocks = markdownBlocks([
    "# Plan", "First line", "second line", "", "- [x] Done step", "- [ ] Open step", "  wrapped", "",
    "| A | B |", "| --- | --- |", "| 1 | 2 |", "", "```", "# not a heading", "```", "<!-- hidden -->",
  ].join("\n"));
  assert.deepEqual(blocks, [
    { kind: "heading", level: 1, text: "Plan" },
    { kind: "text", text: "First line second line" },
    { kind: "list", items: [{ depth: 0, text: "Done step", done: true }, { depth: 0, text: "Open step wrapped", done: false }] },
    { kind: "table", rows: [["A", "B"], ["1", "2"]] },
    { kind: "code", text: "# not a heading" },
  ]);
});

test("a frame's lines become headings, buttons, fields, rows, and notices", () => {
  const parts = parseLines("# Pantry\n\n[ Save ]\nName: Milk\n- Eggs | 6 days\n* Rice\n! Milk expires soon\nPoint at the barcode");
  assert.deepEqual(parts.map(({ kind }) => kind), ["heading", "button", "field", "row", "row", "notice", "text"]);
  assert.deepEqual(parts[1], { kind: "button", text: "Save" });
  assert.deepEqual(parts[2], { kind: "field", text: "Name", value: "Milk" });
  assert.deepEqual(parts[3], { kind: "row", text: "Eggs", value: "6 days" });
  assert.deepEqual(parts[4], { kind: "row", text: "Rice", value: "" });
  assert.equal(frameId("Confirm item!", ["confirm-item", "confirm-item-2"]), "confirm-item-3");
  assert.equal(frameId("???", []), "frame");
});

test("frame groups preserve flow order and canvas positions", () => {
  const frames = [{ id: "a", flow: "Add an item" }, { id: "b" }, { id: "c", flow: "Add an item" }];
  assert.deepEqual(frameGroups(frames).map(([name, frames]) => [name, frames.map(frame => frame.id)]), [["Add an item", ["a", "c"]], ["", ["b"]]]);
  assert.deepEqual(framePosition(frames[0], 1), { x: 264, y: 0 });
  const moved = moveFrame(frames, "a", -10, 48);
  assert.deepEqual(framePosition(moved[0], 1), { x: 0, y: 48 });
  assert.deepEqual(reorderFrame(frames, "c", -1).map(frame => frame.id), ["c", "b", "a"]);
  assert.deepEqual(reorderFrame(frames, "c", 1), frames);
});

test("a theme warns when its text or buttons are hard to read", () => {
  assert.equal(Math.round(contrast("#000000", "#ffffff")), 21);
  assert.equal(onColour("#1565a8"), "#ffffff");
  assert.equal(onColour("#ffe34d"), "#111111");
  const theme = { page: "#ffffff", text: "#1a1a1a", primary: "#2f5bd3" };
  assert.deepEqual(readability(theme), []);
  assert.equal(readability({ ...theme, text: "#cccccc", primary: "#eeeeee" }).length, 2);
});

test("a photo's common colours make a readable theme", () => {
  const pixels = [];
  const paint = (rgb, count) => { for (let i = 0; i < count; i += 1) pixels.push(...rgb, 255); };
  paint([240, 230, 210], 60); paint([40, 30, 20], 20); paint([250, 220, 0], 15); paint([30, 90, 200], 10); paint([9, 9, 9], 0);
  pixels.push(255, 0, 0, 0);
  const theme = photoTheme(Uint8ClampedArray.from(pixels), "stall.jpg");
  assert.equal(theme.source, "From a photo: stall.jpg");
  assert.deepEqual(readability(theme), []);
  assert.ok(contrast(theme.accent, theme.page) >= 3);
  assert.notEqual(theme.primary, theme.accent);
  assert.equal(photoTheme(Uint8ClampedArray.from([1, 2, 3, 0])), null);
  const grey = photoTheme(Uint8ClampedArray.from([200, 200, 200, 255, 120, 120, 120, 255]), "grey.png");
  assert.match(grey.page, /^#[0-9a-f]{6}$/);
});

const mapFile = (path, uses = [], state = "") => ({ path, uses, state, attempts: [], planned: [], from: [] });
const pantry = [
  mapFile("pages/Home.jsx", ["ui/List.jsx"]), mapFile("ui/List.jsx", ["api/search.js", "api/store.js"]),
  mapFile("api/search.js", ["api/store.js"]), mapFile("api/store.js"), mapFile("api/lookup.js"),
  mapFile("api/loop.js", ["api/cycle.js"]), mapFile("api/cycle.js", ["api/loop.js"]),
];

test("a change reaches the files that use it, then the files that use those", () => {
  assert.deepEqual(impact(pantry, "api/store.js"), { direct: ["api/search.js", "ui/List.jsx"], reached: ["pages/Home.jsx"] });
  assert.deepEqual(impact(pantry, ["api/store.js", "api/search.js"]), { direct: ["ui/List.jsx"], reached: ["pages/Home.jsx"] });
  assert.deepEqual(impact(pantry, "api/lookup.js"), { direct: [], reached: [] });
  assert.deepEqual(impact(pantry, "api/loop.js"), { direct: ["api/cycle.js"], reached: [] });
  assert.deepEqual(usersOf(pantry).get("api/store.js"), ["ui/List.jsx", "api/search.js"]);
});

test("files that use others sit left of what they use, even in a cycle", () => {
  const columns = layers(pantry.slice(0, 5)).map(column => column.map(({ path }) => path));
  assert.deepEqual(columns, [["pages/Home.jsx"], ["ui/List.jsx"], ["api/search.js"], ["api/lookup.js", "api/store.js"]]);
  assert.equal(layers(pantry.slice(5)).flat().length, 2);
  assert.equal(fileName("api/store.js"), "store.js");
});

test("the map draws live work and what a selected change reaches", () => {
  const live = pantry.map(file => file.path === "api/search.js" ? { ...file, state: "editing" } : file);
  const near = focus(live, "").map(({ path }) => path);
  assert.deepEqual(near, ["ui/List.jsx", "api/search.js", "api/store.js"]);
  const chosen = focus(pantry, "api/store.js").map(({ path }) => path);
  assert.deepEqual(chosen, ["pages/Home.jsx", "ui/List.jsx", "api/search.js", "api/store.js"]);
  assert.equal(focus(pantry, "", 3).length, 3);
});

const HOUR = 3_600_000;
const at = hours => new Date(Date.UTC(2026, 11, 14, 9) + hours * HOUR).toISOString();
function ran(start, hours, dollars = 1, status = "succeeded") {
  return { status, created_at: at(start), finished_at: hours === null ? "" : at(start + hours), dollars };
}
function job(id, attempts, { prerequisites = [], done = false, blockers = [] } = {}) {
  return { id, title: id, attempts, prerequisites, done, blockers };
}

test("estimates come only from enough finished tasks, with a range and its confidence", () => {
  const tasks = [job("a", [ran(0, 1, 2), ran(1, 1, 1, "failed")], { done: true }), job("b", [ran(2, 1, null)]),
    job("c", [ran(3, 3, 3)], { done: true }), job("d", [ran(6, 2, 0.5, "running")]), job("e", [])];
  const past = history(tasks);
  assert.deepEqual(past.minutes, [120, 60, 180]);
  assert.deepEqual(past.dollars, [3, 3]);
  assert.equal(past.spent, 6.5);
  assert.deepEqual([past.reported, past.attempts], [4, 4]);
  assert.deepEqual(estimate([1, 2]), { count: 2, enough: false });
  const range = estimate(past.minutes);
  assert.deepEqual([range.low, range.mid, range.high, range.confidence], [90, 120, 150, "low"]);
  assert.equal(estimate(Array.from({ length: 8 }, (_, i) => i)).confidence, "medium");
  assert.equal(estimate(Array.from({ length: 12 }, (_, i) => i)).confidence, "high");
  assert.equal(ENOUGH, 3);
});

test("the parts of an estimate add up to its total", () => {
  const tasks = [job("a", [], { done: true }), job("b", []), job("c", []), job("d", [])];
  const third = { enough: true, low: 0.333, mid: 0.5, high: 1.006 };
  const { rows, total } = breakdown(tasks, { enough: false }, third);
  assert.equal(rows.length, 3);
  assert.equal(total.minutes, null);
  assert.deepEqual(total.dollars, { low: 0.99, mid: 1.5, high: 3.03 });
  assert.equal(rows.reduce((sum, row) => sum + row.dollars.low, 0).toFixed(2), "0.99");
});

test("a task is never scheduled before its prerequisites finish", () => {
  const now = Date.parse(at(10));
  const hour = { enough: true, low: 30, mid: 60, high: 90 };
  const asked = { status: "needs_input", created_at: at(8), finished_at: at(9), decision: { answer: "" } };
  const tasks = [
    job("later", [], { prerequisites: ["next"] }), job("next", [], { prerequisites: ["first"] }),
    job("first", [ran(0, 2)], { done: true }), job("live", [ran(9.5, null, null, "running")]),
    job("asked", [asked]), job("decide", [], { blockers: [["decision", "x"]] }),
  ];
  const plan = schedule(tasks, now, hour);
  const row = id => plan.rows.find(({ task }) => task.id === id);
  assert.deepEqual(row("first").bars, [{ start: Date.parse(at(0)), end: Date.parse(at(2)), status: "succeeded" }]);
  assert.equal(row("first").planned, null);
  assert.deepEqual(row("next").planned, { start: now, end: now + HOUR });
  assert.deepEqual(row("later").planned, { start: now + HOUR, end: now + 2 * HOUR });
  assert.ok(plan.rows.indexOf(row("next")) < plan.rows.indexOf(row("later")));
  assert.deepEqual(row("live").planned, { start: now, end: Date.parse(at(10.5)) });
  assert.equal(row("live").bars[0].end, now);
  assert.equal(row("asked").note, "Starts after your decision");
  assert.equal(row("decide").note, "Starts after a decision");
  assert.equal(plan.finish, now + 2 * HOUR);
  const unknown = schedule(tasks, now, { enough: false });
  assert.equal(unknown.finish, null);
  assert.equal(unknown.rows.find(({ task }) => task.id === "next").note, "Not estimated yet");
});

test("finished work with no recorded times does not hold back what follows", () => {
  const now = Date.parse(at(0));
  const tasks = [job("b", [], { prerequisites: ["a"] }), job("a", [{ status: "succeeded", created_at: "", finished_at: "" }])];
  const plan = schedule(tasks, now, { enough: true, low: 1, mid: 1, high: 1 });
  assert.deepEqual(plan.rows.find(({ task }) => task.id === "b").planned, { start: now, end: now + 60_000 });
});

test("time marks stay few, and words describe minutes and waiting work", () => {
  assert.deepEqual(ticks(0, 40 * 60_000), { step: 5 * 60_000, marks: [0, 5, 10, 15, 20, 25, 30, 35, 40].map(m => m * 60_000) });
  assert.equal(ticks(0, 30 * 86_400_000).step, 7 * 86_400_000);
  assert.equal(ticks(0, 400 * 86_400_000).marks.length <= 9, true);
  assert.deepEqual([0.2, 45, 60, 135, 2880].map(minutesText), ["under a minute", "45 min", "1 h", "2 h 15 min", "2.0 days"]);
  const done = [1, 2, 3].map(i => job(`d${i}`, [ran(i, 1, 2)], { done: true }));
  assert.match(waitingCost(done, [job("w", [])]), /^About 1 h to 1 h of agent time and \$2\.00 to \$2\.00 once answered\. How each answer/);
  assert.match(waitingCost([], [job("w", [])]), /^Too little history to estimate it\./);
});

test("check times read as seconds, then minutes, and say when they are not known", () => {
  const ran = seconds => checkTime({ command: "pytest", status: "passed", seconds });
  assert.deepEqual([ran(0.04), ran(12.25), ran(125), ran(null)], ["under 0.1 s", "12.3 s", "2 min 5 s", "Not recorded"]);
  assert.equal(checkTime({ command: "", status: "passed", seconds: null }), "");
  assert.equal(checkTime({ command: "pytest", status: "missing", seconds: null }), "");
});

test("references are grouped by topic, with references without a topic last", () => {
  const sources = [{ title: "A", topic: "Dates" }, { title: "B", topic: "" }, { title: "C", topic: "Barcodes" }, { title: "D", topic: "Dates" }];
  assert.deepEqual(topicGroups(sources).map(({ topic, rows }) => [topic, rows.map(({ index }) => index)]),
    [["Barcodes", [2]], ["Dates", [0, 3]], ["", [1]]]);
  assert.equal(siteName("https://tc39.es/proposal"), "tc39.es");
  assert.equal(siteName("not a link"), "");
});

test("a reference says which spec revisions use it", () => {
  const source = { title: "A", url: "https://a.example" };
  const approved = { number: 1, sources: [source] };
  assert.deepEqual(usedIn(source, { spec: { approved, latest: approved } }), [{ label: "Spec revision 1", href: "#specs" }]);
  assert.deepEqual(usedIn(source, { spec: { approved, latest: { number: 2, sources: [source] } } }), [
    { label: "Spec revision 1", href: "#specs" }, { label: "Spec draft 2", href: "#specs" },
  ]);
  assert.deepEqual(usedIn({ ...source, title: "B" }, { spec: { approved, latest: approved } }), []);
  assert.deepEqual(usedIn(source, {}), []);
});

test("reference usage links explicit citations in tasks, decisions and sketch notes", () => {
  const source = { title: "A", url: "https://a.example/docs" };
  const task = { id: "one", title: "Use A", goal: "See https://a.example/docs.", attempts: [
    { decision: { question: { question: "Use A?" }, answer: "Yes", reason: "See https://a.example/docs" } },
  ] };
  const grouped = { nodes: [{ id: "n", text: source.url }], groups: [{ name: "Dates", nodes: ["n"] }] };
  assert.deepEqual(usedIn(source, { sketch: { content: grouped } }), [
    { label: "Brainstorm: Dates", href: "#brainstorm/n" },
  ]);
  const other = { id: "two", title: "Other", goal: "See https://a.example/docs-extra", attempts: [] };
  const context = { board: { tasks: [task, other] }, sketch: { content: { nodes: [
    { text: "Expiry\nhttps://a.example/docs" },
  ] } } };
  assert.deepEqual(usedIn(source, context), [
    { label: "Task: Use A", href: "#roadmap/one" },
    { label: "Decision: Use A?", href: "#needs/history" },
    { label: "Brainstorm: Expiry", href: "#brainstorm" },
  ]);
});

test("criteria are read the way the coordinator numbers them, and a draft marks its changes", () => {
  const text = "# Heading\n- AC-1: Items are listed.\n2. [ ] AC-2 Dates are saved.\nA new one\n\n";
  assert.deepEqual(criteriaRows(text), [
    { key: "AC-1", text: "Items are listed." }, { key: "AC-2", text: "Dates are saved." }, { key: "", text: "A new one" }]);
  const approved = { number: 1, criteria: "AC-1: Items are listed.\nAC-2: Dates." };
  const latest = { number: 2, criteria: "AC-1: Items are listed.\nAC-2: Dates are saved.\nAC-3: Print." };
  assert.deepEqual(compareCriteria(latest, approved).map(({ change }) => change), ["", "changed", "added"]);
  assert.deepEqual(compareCriteria(approved, approved).map(({ change }) => change), ["", ""]);
  assert.deepEqual(compareCriteria(null, null), []);
});

test("the overview adds up time and spend, and lists the latest activity", () => {
  const attempt = (from, to, dollars, events = []) => ({ created_at: from, finished_at: to, dollars, events });
  const tasks = [
    { title: "One", attempts: [attempt("2026-01-01T10:00:00Z", "2026-01-01T10:30:00Z", 1.5, [["progress", "Wrote", "2026-01-01T10:10:00Z"]])] },
    { title: "Two", attempts: [attempt("2026-01-01T11:00:00Z", "", null, [["started", "", "2026-01-01T11:00:00Z"]])] },
  ];
  assert.deepEqual(projectTotals(tasks, "2026-01-01T12:00:00Z"), { attempts: 2, minutes: 90, dollars: 1.5, unmeasured: 1 });
  assert.deepEqual(recentActivity(tasks).map(({ task, message }) => [task.title, message]), [["Two", "started"], ["One", "Wrote"]]);
  assert.deepEqual([hoursText(5), hoursText(90), hoursText(1500)], ["5 min", "1 h 30 min", "1 d 1 h"]);
  assert.deepEqual([needLink({ kind: "spec" }), needLink({ kind: "merge", task: "t" }), needLink({ kind: "question", task: "t" })],
    ["#specs", "#merge/t", "#needs/t"]);
});

test("overview estimates use the timeline and never invent missing spend", () => {
  const now = Date.parse("2026-01-01T12:00:00Z");
  const finished = [1, 2, 3].map(id => ({ id: String(id), done: true, prerequisites: [], attempts: [{ status: "succeeded", created_at: "2026-01-01T10:00:00Z", finished_at: "2026-01-01T10:30:00Z", dollars: 2 }] }));
  const waiting = { id: "4", done: false, prerequisites: ["3"], attempts: [] };
  assert.deepEqual(projectEstimates([...finished, waiting], now), { minutesLeft: 30, totalSpend: { low: 8, high: 8 }, unmeasured: 0 });
  assert.deepEqual(projectEstimates([waiting], now), { minutesLeft: null, totalSpend: null, unmeasured: 0 });
  assert.deepEqual(projectEstimates(finished, now), { minutesLeft: 0, totalSpend: { low: 6, high: 6 }, unmeasured: 0 });
  finished[0].attempts[0].dollars = null;
  assert.equal(projectEstimates([...finished, waiting], now).totalSpend, null);
});

test("the Library filters by kind, who saved it, and every search word", () => {
  const items = [
    { kind: "api", title: "Open Food Facts", detail: "Barcodes", url: "", added_by: "builder" },
    { kind: "check", title: "Journey", detail: "python -m unittest", url: "", added_by: "arachne" },
  ];
  assert.equal(filterLibrary(items).length, 2);
  assert.deepEqual(filterLibrary(items, { kind: "check" }).map(({ title }) => title), ["Journey"]);
  assert.deepEqual(filterLibrary(items, { by: "builder" }).map(({ title }) => title), ["Open Food Facts"]);
  assert.deepEqual(filterLibrary(items, { by: "arachne", search: "python unittest" }).map(({ title }) => title), ["Journey"]);
  assert.equal(filterLibrary(items, { search: "food journey" }).length, 0);
});

test("a repository name comes from the project name", () => {
  assert.equal(repoSlug("Pantry Planner 2!"), "pantry-planner-2");
  assert.equal(repoSlug("  .Hidden--name.  "), "hidden-name.");
  assert.equal(repoSlug("!!!"), "project");
  assert.equal(repoSlug("x".repeat(150)).length, 100);
});

test("routes change as copies, keep their order, and lose a removed model", () => {
  const empty = { models: [], routes: {}, projects: {} };
  const big = { key: "big", model: "gpt-big", host: "hosted", tools: true, context: 200000 };
  const coder = { key: "coder", model: "qwen-coder", host: "local", tools: true, context: 64000 };
  let config = withModel(withModel(empty, big), coder);
  assert.deepEqual(empty.models, []);
  config = addRoute(config, "", "implementation", { runner: "codex", model: "big" });
  config = addRoute(config, "", "implementation", { runner: "codex", model: "coder" });
  config = addRoute(config, "p", "implementation", { runner: "scripted", model: "coder" });
  assert.deepEqual(effectiveRoutes(config, "p", "implementation").scope, "project");
  assert.deepEqual(effectiveRoutes(config, "q", "implementation").entries.map(({ model }) => model), ["big", "coder"]);
  const moved = moveRoute(config, "", "implementation", 1, -1);
  assert.deepEqual(moved.routes.implementation.map(({ model }) => model), ["coder", "big"]);
  assert.deepEqual(moveRoute(config, "", "implementation", 0, -1), config);
  assert.deepEqual(removeRoute(config, "p", "implementation", 0).projects.p.routes, {});
  const pruned = withoutModel(setLocalOnly(config, "p", true), "coder");
  assert.deepEqual(pruned.routes.implementation, [{ runner: "codex", model: "big" }]);
  assert.deepEqual(pruned.projects.p, { local_only: true, routes: {} });
  const runners = [{ id: "codex", name: "Codex" }];
  assert.equal(routeText({ runner: "codex", model: "big" }, config.models, runners), "Codex with gpt-big (hosted)");
  assert.equal(routeText({ runner: "cline", model: "gone" }, config.models, runners), "cline with a removed model");
});

const ollama = (running, models = []) => ({ provider: "ollama", name: "Ollama", url: "http://127.0.0.1:11434", default: true, running, models, error: "" });

test("agent health groups attempts by route, and keeps what is not measured unknown", () => {
  const at = minutes => new Date(Date.UTC(2026, 11, 1, 9) + minutes * 60_000).toISOString();
  const attempt = (id, runner, model, host, { status = "succeeded", start = 0, took = 30, dollars = 1, commit = "", decision = null, note = "" } = {}) => ({
    id, runner_id: runner, runner, model, host, status, created_at: at(start), finished_at: took === null ? "" : at(start + took),
    dollars, decision, result: commit || note ? { commit, note, outcome: commit ? "candidate" : "error" } : null, events: [],
  });
  const claude = ["claude", "sonnet", "hosted"];
  const local = ["codex", "qwen", "local"];
  const tasks = [
    // Newest attempt first, as the board lists them.
    { id: "a", title: "Item list", approved_commit: "c1", attempts: [attempt("a2", ...local, { start: 50, dollars: null, note: "Checks failed" }), attempt("a1", ...claude, { commit: "c1" })] },
    { id: "b", title: "Expiry", approved_commit: "", attempts: [attempt("b2", ...local, { status: "failed", start: 90, took: 10, dollars: null, note: "Model crashed" }), attempt("b1", ...local, { status: "failed", start: 60, took: 20, dollars: null })] },
    { id: "c", title: "Reminders", approved_commit: "", attempts: [attempt("c1", ...claude, { status: "needs_input", took: null, decision: { answer: "" } })] },
  ];
  const reviews = { b: { attempt: "b2", checks: [{ status: "failed" }] } };
  const config = {
    models: [{ key: "q", model: "qwen", host: "local" }, { key: "s", model: "sonnet", host: "hosted" }, { key: "o", model: "other", host: "local" }],
    routes: { implementation: [{ runner: "claude", model: "s" }, { runner: "codex", model: "q" }, { runner: "codex", model: "o" }] },
    projects: {}, paused: [{ runner: "codex", model: "o" }],
  };
  const runners = [{ id: "claude", name: "Claude Code", available: true }, { id: "codex", name: "Codex", available: true }];
  const rows = routeHealth(tasks, reviews, { config, project: "p", runners, servers: [ollama(true, ["qwen"])] });
  assert.deepEqual(rows.map(({ status }) => status), ["Healthy", "Degraded", "Paused"]);
  const [hosted, qwen, other] = rows;
  assert.deepEqual([hosted.attempts, hosted.firstTime, hosted.asked, hosted.medianMinutes, hosted.costPerVerified], [2, { passed: 1, of: 2 }, 1, 30, 1]);
  assert.deepEqual([qwen.attempts, qwen.firstTime, qwen.asked, qwen.medianMinutes, qwen.costPerVerified], [3, { passed: 0, of: 1 }, 0, 20, null]);
  assert.match(qwen.problem, /^Failed its last 3 attempts\. Latest: Model crashed/);
  assert.deepEqual([other.attempts, other.firstTime, other.asked, other.medianMinutes, other.route.order], [0, null, null, null, 3]);
  assert.equal(routeLabel(qwen), "Codex · qwen · on this computer through Ollama");
  assert.equal(routeLabel({ name: "Scripted", model: "", host: "" }), "Scripted · its default model · where it ran is not recorded");
  assert.deepEqual(sharedTasks(tasks).map(({ task, routes }) => [task.title, routes]), [["Item list", 2]]);
  assert.equal(routeKey(tasks[0].attempts[0]), "codex|qwen|local|ollama");
  const offline = routeHealth(tasks, reviews, { config, project: "p", runners: [{ id: "codex", name: "Codex", available: false, detail: "Install it." }, runners[0]], servers: [ollama(false)] });
  assert.match(offline.find(({ model }) => model === "qwen").problem, /^Codex is not available here\. Install it\./);
  const down = routeHealth([], {}, { config, project: "p", runners, servers: [ollama(false)] });
  assert.match(down.find(({ model }) => model === "qwen").problem, /^Ollama is not running/);
  const missing = routeHealth([], {}, { config: { ...config, paused: [] }, project: "p", runners, servers: [ollama(true)] });
  assert.match(missing.find(({ model }) => model === "other").problem, /ollama pull other/);
  assert.equal(missing.find(({ model }) => model === "sonnet").status, "Not tried");
});

test("pausing a route is saved in the routes, and the project's own routes come first", () => {
  const config = { models: [{ key: "q", model: "qwen", host: "local" }], routes: { implementation: [{ runner: "codex", model: "q" }] }, projects: {} };
  const paused = togglePaused(config, "codex", "q");
  assert.deepEqual(paused.paused, [{ runner: "codex", model: "q" }]);
  assert.equal(config.paused, undefined);
  assert.equal("paused" in togglePaused(paused, "codex", "q"), false);
  assert.equal(configuredRoutes(paused, "p")[0].paused, true);
  const own = { ...config, projects: { p: { routes: { implementation: [{ runner: "scripted", model: "q" }, { runner: "codex", model: "gone" }] } } } };
  assert.deepEqual(configuredRoutes(own, "p").map(({ runner, order, of }) => [runner, order, of]), [["scripted", 1, 2]]);
  assert.deepEqual(configuredRoutes(null, "p"), []);
  assert.deepEqual([median([]), median([3, 1, 2]), median([4, 1, 3, 2])], [null, 2, 2.5]);
  const task = { approved_commit: "" };
  assert.equal(verified(task, { id: "x", result: null }, undefined), false);
  assert.equal(verified(task, { id: "x", result: { commit: "c" } }, { attempt: "x", checks: [{ status: "passed" }] }), true);
  assert.equal(verified(task, { id: "x", result: { commit: "c" } }, { attempt: "y", checks: [{ status: "passed" }] }), false);
});

test("a local model names Ollama or Unsloth, and health asks the server it uses", () => {
  assert.deepEqual(hostChoice("hosted", "http://x"), { host: "hosted" });
  assert.deepEqual(hostChoice("local", ""), { host: "local", provider: "ollama", url: "" });
  assert.deepEqual(hostChoice("unsloth", " http://127.0.0.1:9000 "), { host: "local", provider: "unsloth", url: "http://127.0.0.1:9000" });
  const studio = { key: "s", model: "qwen3", host: "local", provider: "unsloth", url: "" };
  const runners = [{ id: "codex", name: "Codex", available: true }];
  assert.equal(routeText({ runner: "codex", model: "s" }, [studio], runners), "Codex with qwen3 (Unsloth)");
  const unsloth = { provider: "unsloth", name: "Unsloth", url: "http://127.0.0.1:8888", default: true, running: true, models: [], error: "", key: true };
  const own = { ...unsloth, url: "http://127.0.0.1:9000", default: false, models: ["qwen3"] };
  const servers = [ollama(true, ["qwen3"]), unsloth, own];
  assert.equal(serverFor(servers, "unsloth"), unsloth);
  assert.equal(serverFor(servers, "unsloth", "http://127.0.0.1:9000"), own);
  assert.equal(serverFor(servers, "unsloth", "http://127.0.0.1:1"), null);
  const config = { models: [studio], routes: { implementation: [{ runner: "codex", model: "s" }] }, projects: {} };
  const [row] = routeHealth([], {}, { config, project: "p", runners, servers });
  assert.equal(routeLabel(row), "Codex · qwen3 · on this computer through Unsloth");
  assert.match(row.problem, /^qwen3 is not loaded in Unsloth\. Load qwen3 in Unsloth/);
  const moved = { ...config, models: [{ ...studio, url: own.url }] };
  assert.equal(routeHealth([], {}, { config: moved, project: "p", runners, servers })[0].status, "Not tried");
  const down = routeHealth([], {}, { config, project: "p", runners, servers: [{ ...unsloth, running: false }] })[0];
  assert.match(down.problem, /^Unsloth is not running at http:\/\/127\.0\.0\.1:8888\. Start it and check that AGENT_SDLC_UNSLOTH_API_KEY is its API key, then reload/);
  // An attempt that ran on Unsloth is its own route, apart from the same model on Ollama.
  const attempt = { id: "a", runner_id: "codex", runner: "Codex", model: "qwen3", host: "local", provider: "unsloth", address: unsloth.url, status: "succeeded", created_at: "", finished_at: "", events: [] };
  assert.equal(routeKey(attempt), "codex|qwen3|local|unsloth");
  assert.notEqual(routeKey(attempt), routeKey({ ...attempt, provider: "" }));
});

test("the project editor link preserves drive letters and escapes path data", () => {
  assert.equal(projectEditorUrl("D:\\My app\\a#b%3A", ""), "vscode://file/D:/My%20app/a%23b%253A");
  assert.equal(projectEditorUrl("/srv/team:one/a:b?x", ""), "vscode://file/srv/team%3Aone/a%3Ab%3Fx");
  assert.equal(projectEditorUrl("", "https://github.com/owner/project"), "vscode://vscode.git/clone?url=https%3A%2F%2Fgithub.com%2Fowner%2Fproject");
});
