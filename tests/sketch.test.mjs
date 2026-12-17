import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addSketchNodes, emptySketch, previewSketchLayout, readSketch, undoSketchLayout,
} from "../prototype/sketch-state.mjs";

test("undo an applied layout after reading a canvas an older version saved", () => {
  const data = new Map();
  const storage = { getItem: key => data.get(key) ?? null };
  const store = sketch => data.set("agent-sdlc:sketch:first", JSON.stringify(sketch));
  const ids = ["note", "box", "ellipse"];
  const withNodes = addSketchNodes(readSketch(storage, "first"), [
    { kind: "note", text: "Keep this idea" },
    { kind: "box", text: "Next step" },
    { kind: "ellipse", text: "Review" },
  ], () => ids.shift());
  const drawing = { ...withNodes, edges: [{ from: "note", to: "box" }, { from: "box", to: "ellipse" }] };
  store(drawing);

  const preview = previewSketchLayout(drawing, ["ellipse", "box", "note"]);
  assert.deepEqual(readSketch(storage, "first"), drawing);
  assert.deepEqual(readSketch(storage, "second"), emptySketch);
  assert.deepEqual(preview.nodes.map(({ id, text }) => [id, text]), [
    ["ellipse", "Review"], ["box", "Next step"], ["note", "Keep this idea"],
  ]);
  assert.deepEqual(preview.edges, drawing.edges);
  store(preview);
  assert.deepEqual(undoSketchLayout(readSketch(storage, "first")), drawing);
});

test("reject incomplete, duplicate, or invented items in an AI order", () => {
  const sketch = { nodes: [{ id: "original", x: 16, y: 16 }], edges: [], undo: null };
  for (const order of [[], ["original", "original"], ["invented"]]) {
    assert.throws(() => previewSketchLayout(sketch, order), /existing item exactly once/);
  }
});
