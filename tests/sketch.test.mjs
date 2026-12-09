import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addSketchNodes, previewSketchLayout, readSketch, saveSketch, undoSketchLayout,
} from "../prototype/sketch-state.mjs";

test("persist a drawn canvas per project and undo an applied layout after reopening", () => {
  const data = new Map();
  const storage = {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
  };
  const blank = readSketch(storage, "first");
  const ids = ["note", "box", "ellipse"];
  const withNodes = addSketchNodes(blank, [
    { kind: "note", text: "Keep this idea" },
    { kind: "box", text: "Next step" },
    { kind: "ellipse", text: "Review" },
  ], () => ids.shift());
  const drawing = { ...withNodes, edges: [{ from: "note", to: "box" }, { from: "box", to: "ellipse" }] };
  saveSketch(storage, "first", drawing);

  const preview = previewSketchLayout(drawing, ["ellipse", "box", "note"]);
  assert.deepEqual(readSketch(storage, "first"), drawing);
  assert.deepEqual(readSketch(storage, "second"), blank);
  assert.deepEqual(preview.nodes.map(({ id, text }) => [id, text]), [
    ["ellipse", "Review"], ["box", "Next step"], ["note", "Keep this idea"],
  ]);
  assert.deepEqual(preview.edges, drawing.edges);
  saveSketch(storage, "first", preview);
  assert.deepEqual(undoSketchLayout(readSketch(storage, "first")), drawing);
});

test("reject incomplete, duplicate, or invented items in an AI order", () => {
  const sketch = { nodes: [{ id: "original", x: 16, y: 16 }], edges: [], undo: null };
  for (const order of [[], ["original", "original"], ["invented"]]) {
    assert.throws(() => previewSketchLayout(sketch, order), /existing item exactly once/);
  }
});
