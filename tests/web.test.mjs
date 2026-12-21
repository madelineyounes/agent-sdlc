import assert from "node:assert/strict";
import { test } from "node:test";
import { explainChoice } from "../prototype/learn.mjs";
import { fileName, focus, impact, layers, usersOf } from "../web/codemap.mjs";
import { checkSummary, duration, formatChecks, graphColumns, mergeable, money, numberedAttempts, parseChecks, parseTags, waitingOn } from "../web/format.mjs";
import { markdownBlocks } from "../web/markdown.mjs";
import { contrast, frameId, onColour, parseLines, photoTheme, readability } from "../web/uispec.mjs";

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
