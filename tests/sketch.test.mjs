import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addSketchNodes, arrowLine, changeSketch, drawingItem, emptySketch, groupBounds, groupSketch, openSketch, readSketch,
  removeSketchNodes, rewordSketch, sketchSize, tidySketch, undoSketch,
} from "../web/sketch-state.mjs";

const old = { nodes: [
  { id: "a", kind: "note", text: "Keep this idea", x: 16, y: 16 },
  { id: "b", kind: "box", text: "Next step", x: 210, y: 16 },
  { id: "c", kind: "ellipse", text: "Review", x: 404, y: 16 },
], edges: [{ from: "a", to: "b" }, { from: "b", to: "c" }], undo: null };
const places = sketch => sketch.nodes.map(({ id, x, y }) => [id, x, y]);
const overlaps = ({ nodes }) => nodes.some((one, index) => nodes.slice(index + 1).some(two => {
  const [a, b] = [sketchSize(one), sketchSize(two)];
  return one.x < two.x + b.width && two.x < one.x + a.width && one.y < two.y + b.height && two.y < one.y + a.height;
}));

test("open a board an older version saved, and undo the layout it remembers", () => {
  const data = new Map([["agent-sdlc:sketch:first", JSON.stringify({ ...old, undo: old.nodes.map(node => ({ ...node, y: 200 })) })]]);
  const storage = { getItem: key => data.get(key) ?? null };
  const sketch = readSketch(storage, "first");
  assert.deepEqual(places(sketch), places(old));
  assert.deepEqual(sketch.nodes.map(({ color }) => color), ["yellow", "paper", "paper"]);
  assert.deepEqual(undoSketch(sketch).nodes.map(({ y }) => y), [200, 200, 200]);
  assert.deepEqual(undoSketch(sketch).edges, old.edges);
  assert.deepEqual(readSketch(storage, "second"), emptySketch);
});

test("undo returns the board from before each change", () => {
  const start = openSketch(old);
  const first = changeSketch(start, tidySketch(start), "Tidy the layout", "now");
  const second = changeSketch(first, removeSketchNodes(first, ["b"]), "Delete items", "later");
  assert.deepEqual(second.edges, []);
  assert.equal(second.undo.label, "Delete items");
  assert.equal(second.undo.undo, undefined);
  const back = undoSketch(second, first.undo);
  assert.deepEqual(back, first);
  assert.deepEqual(undoSketch(back), start);
  assert.equal(undoSketch(start), start);
});

test("group notes in columns without changing their text or overlapping", () => {
  const nodes = Array.from({ length: 14 }, (_, index) => ({ kind: "note", text: `Idea ${index} `.repeat(index * 3 + 1).slice(0, 400).trim() }));
  let next = 0;
  const sketch = addSketchNodes(emptySketch, nodes, { id: () => `n${next++}` });
  assert.equal(overlaps(sketch), false);
  const grouped = groupSketch(sketch, [{ name: "Adding", nodes: ["n3", "n1"] }, { name: "Expiry", nodes: ["n13", "n12"] }]);
  assert.deepEqual(grouped.nodes.map(({ id, text }) => [id, text]), sketch.nodes.map(({ id, text }) => [id, text]));
  assert.equal(overlaps(grouped), false);
  assert.equal(overlaps(tidySketch(sketch)), false);
  const [one, two] = grouped.groups.map(group => groupBounds(grouped, group));
  assert.ok(one.right < two.left);
  assert.deepEqual(removeSketchNodes(grouped, ["n1", "n3"]).groups.map(({ name }) => name), ["Expiry"]);
  for (const ids of [["n1", "n1"], ["invented"]]) {
    assert.throws(() => groupSketch(sketch, [{ name: "Bad", nodes: ids }]), /at most once/);
  }
});

test("reword only the given items", () => {
  const sketch = rewordSketch(openSketch(old), [{ id: "a", text: "Clearer idea" }]);
  assert.deepEqual(sketch.nodes.map(({ text }) => text), ["Clearer idea", "Next step", "Review"]);
  assert.deepEqual(places(sketch), places(old));
});

test("arrows stop at the edges of the items they join", () => {
  const [a, b] = openSketch(old).nodes.map(node => ({ ...node, y: 100 }));
  const line = arrowLine(a, { ...b, x: 500 });
  assert.equal(line.x1, a.x + 176 + 2);
  assert.equal(line.x2, 500 - 6);
});

test("drawings keep their shape, stay small, and are left alone by a layout", () => {
  const item = drawingItem(Array.from({ length: 1000 }, (_, index) => [100 + index, 50.4 + index % 7]));
  assert.ok(item.points.length <= 300);
  assert.deepEqual([item.x, Math.min(...item.points.map(([x]) => x)), Math.min(...item.points.map(([, y]) => y))], [100, 0, 0]);
  const sketch = addSketchNodes(emptySketch, [item], { id: () => "d" });
  assert.deepEqual(places(tidySketch(sketch)), [["d", 100, 50]]);
});

test("refuse unknown kinds, long text, and a full board", () => {
  assert.throws(() => addSketchNodes(emptySketch, [{ kind: "script", text: "" }]), /known kind/);
  assert.throws(() => addSketchNodes(emptySketch, [{ kind: "note", text: "x".repeat(401) }]), /400/);
  assert.throws(() => addSketchNodes(emptySketch, Array(61).fill({ kind: "note", text: "x" })), /60 items/);
});
