export const sketchKinds = ["note", "box", "ellipse"];
export const maxSketchNodes = 60;
const maxText = 400;
const key = project => `agent-sdlc:sketch:${project}`;

export function sketchPosition(x, y) {
  return { x: Math.min(440, Math.max(8, Math.round(x))), y: Math.min(12_000, Math.max(8, Math.round(y))) };
}

export function readSketch(storage, project) {
  const stored = storage.getItem(key(project));
  if (stored === null) return { nodes: [], edges: [], undo: null };
  const sketch = JSON.parse(stored);
  if (!Array.isArray(sketch?.nodes) || !Array.isArray(sketch.edges)) throw new Error("Invalid saved sketch.");
  const ids = new Set(sketch.nodes.map(node => node.id));
  if (ids.size !== sketch.nodes.length || sketch.edges.some(edge => !ids.has(edge.from) || !ids.has(edge.to))) {
    throw new Error("Invalid saved sketch connections.");
  }
  return sketch;
}

export function saveSketch(storage, project, sketch) {
  storage.setItem(key(project), JSON.stringify(sketch));
}

export function addSketchNodes(sketch, items, id = () => crypto.randomUUID()) {
  if (sketch.nodes.length + items.length > maxSketchNodes) throw new Error("The canvas can hold up to 60 items.");
  if (items.some(item => !sketchKinds.includes(item.kind) || item.text.length > maxText)) {
    throw new Error("Use a note, box, or ellipse with up to 400 characters.");
  }
  const bottom = Math.max(-74, ...sketch.nodes.map(node => node.y));
  const nodes = items.map((item, index) => ({
    id: id(), kind: item.kind, text: item.text,
    ...sketchPosition(16 + index % 3 * 194, bottom + 90 + Math.floor(index / 3) * 96),
  }));
  return { ...sketch, undo: null, nodes: [...sketch.nodes, ...nodes] };
}

export function previewSketchLayout(sketch, order = sketch.nodes.map(node => node.id)) {
  const nodes = new Map(sketch.nodes.map(node => [node.id, node]));
  if (order.length !== nodes.size || new Set(order).size !== nodes.size || order.some(id => !nodes.has(id))) {
    throw new Error("The layout must include every existing item exactly once.");
  }
  return {
    ...sketch,
    nodes: order.map((id, index) => ({
      ...nodes.get(id),
      ...sketchPosition(16 + index % 3 * 194, 16 + Math.floor(index / 3) * 96),
    })),
    undo: sketch.nodes,
  };
}

export function undoSketchLayout(sketch) {
  return sketch.undo ? { ...sketch, nodes: sketch.undo, undo: null } : sketch;
}
