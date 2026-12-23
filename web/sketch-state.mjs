export const sketchKinds = ["note", "box", "ellipse", "text", "library", "drawing"];
export const maxSketchNodes = 60;
export const maxPoints = 300;
const maxText = 400;
const columns = 4;
const across = 256;
const gap = 56;
const left = 40;
const key = project => `agent-sdlc:sketch:${project}`;

export function sketchPosition(x, y) {
  return { x: Math.min(1400, Math.max(8, Math.round(x))), y: Math.min(12_000, Math.max(8, Math.round(y))) };
}

export const emptySketch = { nodes: [], edges: [], groups: [], undo: null };

const parts = ({ nodes, edges, groups }) => ({ nodes, edges, groups });

// Fill in what boards saved by older versions do not have.
export function openSketch(content) {
  if (!content) return emptySketch;
  const node = item => ({
    color: item.kind === "note" ? "yellow" : "paper", stroke: "ink", fill: "solid", library: "", points: [], ...item,
  });
  const { nodes, edges, groups = [], undo = null } = content;
  // Undo used to hold only the items from before a layout.
  const before = Array.isArray(undo) ? { nodes: undo, edges, groups: [], label: "Tidy the layout", at: "" } : undo;
  return { nodes: nodes.map(node), edges, groups, undo: before && { ...before, nodes: before.nodes.map(node) } };
}

// Reads the copy that older versions kept in the browser.
export function readSketch(storage, project) {
  const stored = storage.getItem(key(project));
  if (stored === null) return emptySketch;
  const sketch = JSON.parse(stored);
  if (!Array.isArray(sketch?.nodes) || !Array.isArray(sketch.edges)) throw new Error("Invalid saved sketch.");
  const ids = new Set(sketch.nodes.map(node => node.id));
  if (ids.size !== sketch.nodes.length || sketch.edges.some(edge => !ids.has(edge.from) || !ids.has(edge.to))) {
    throw new Error("Invalid saved sketch connections.");
  }
  return openSketch(sketch);
}

// Sizes come from the text, so layouts and arrows do not depend on what is on screen.
export function sketchSize({ kind, text, points }) {
  if (kind === "drawing") {
    return { width: Math.max(24, ...points.map(([x]) => x)), height: Math.max(24, ...points.map(([, y]) => y)) };
  }
  if (kind === "library") return { width: 196, height: 112 };
  const wide = kind === "ellipse" ? 13 : 17;
  const lines = text.split("\n").reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / wide)), 0);
  if (kind === "text") return { width: 176, height: lines * 24 + 8 };
  return { width: 176, height: Math.max(kind === "note" ? 96 : 72, lines * 22 + (kind === "ellipse" ? 44 : 24)) };
}

function bounds(nodes) {
  const boxes = nodes.map(node => ({ ...node, ...sketchSize(node) }));
  return {
    left: Math.min(...boxes.map(({ x }) => x)), top: Math.min(...boxes.map(({ y }) => y)),
    right: Math.max(...boxes.map(({ x, width }) => x + width)), bottom: Math.max(...boxes.map(({ y, height }) => y + height)),
  };
}

export function groupBounds(sketch, group) {
  return bounds(sketch.nodes.filter(({ id }) => group.nodes.includes(id)));
}

// Where an arrow leaves one item and meets the next, on the edges facing each other.
export function arrowLine(from, to) {
  const middle = node => {
    const { width, height } = sketchSize(node);
    return { x: node.x + width / 2, y: node.y + height / 2, width: width / 2, height: height / 2 };
  };
  const [start, end] = [middle(from), middle(to)];
  const [dx, dy] = [end.x - start.x, end.y - start.y];
  const reach = ({ width, height }, space) => Math.min(
    dx ? (width + space) / Math.abs(dx) : Infinity, dy ? (height + space) / Math.abs(dy) : Infinity, 0.5);
  const [out, back] = [reach(start, 2), reach(end, 6)];
  return { x1: start.x + dx * out, y1: start.y + dy * out, x2: end.x - dx * back, y2: end.y - dy * back };
}

function freeSpot(nodes, item, from) {
  const { width, height } = sketchSize(item);
  const taken = nodes.map(node => ({ ...node, ...sketchSize(node) }));
  for (let y = from.y; ; y += 40) {
    for (let column = 0; column < 3; column += 1) {
      const x = from.x + column * 200;
      if (!taken.some(other => x < other.x + other.width + 16 && other.x < x + width + 16
        && y < other.y + other.height + 16 && other.y < y + height + 16)) return sketchPosition(x, y);
    }
    if (y > 12_000) return sketchPosition(from.x, y);
  }
}

export function addSketchNodes(sketch, items, { id = () => crypto.randomUUID(), from = { x: left, y: 40 } } = {}) {
  if (sketch.nodes.length + items.length > maxSketchNodes) throw new Error("The canvas can hold up to 60 items.");
  if (items.some(item => !sketchKinds.includes(item.kind) || item.text.length > maxText)) {
    throw new Error("Use a known kind of item with up to 400 characters.");
  }
  const nodes = [...sketch.nodes];
  for (const item of openSketch({ nodes: items, edges: [] }).nodes) {
    nodes.push({ ...item, id: id(), ...("x" in item ? sketchPosition(item.x, item.y) : freeSpot(nodes, item, from)) });
  }
  return { ...sketch, nodes };
}

// Keep the points that shape a drawing, measured from its own corner.
export function drawingItem(points) {
  const every = Math.ceil(points.length / maxPoints);
  const kept = points.filter((_, index) => index % every === 0);
  const [x, y] = [Math.min(...kept.map(point => point[0])), Math.min(...kept.map(point => point[1]))];
  return { kind: "drawing", text: "Drawing", x, y, points: kept.map(point => [Math.round(point[0] - x), Math.round(point[1] - y)]) };
}

export function removeSketchNodes(sketch, ids) {
  const keep = id => !ids.includes(id);
  return {
    ...sketch,
    nodes: sketch.nodes.filter(({ id }) => keep(id)),
    edges: sketch.edges.filter(({ from, to }) => keep(from) && keep(to)),
    groups: sketch.groups.map(group => ({ ...group, nodes: group.nodes.filter(keep) })).filter(({ nodes }) => nodes.length),
  };
}

// Put each group in its own column, then the other items in rows below. Drawings stay put.
export function tidySketch(sketch) {
  const byId = new Map(sketch.nodes.map(node => [node.id, node]));
  const places = new Map();
  let top = 40;
  for (let first = 0; first < sketch.groups.length; first += columns) {
    let bottom = top;
    sketch.groups.slice(first, first + columns).forEach((group, column) => {
      let y = top + 40;
      for (const id of group.nodes) {
        places.set(id, sketchPosition(left + column * across, y));
        y += sketchSize(byId.get(id)).height + gap;
      }
      bottom = Math.max(bottom, y);
    });
    top = bottom + 20;
  }
  const loose = sketch.nodes.filter(({ id, kind }) => !places.has(id) && kind !== "drawing");
  for (let first = 0; first < loose.length; first += columns) {
    const row = loose.slice(first, first + columns);
    row.forEach(({ id }, column) => places.set(id, sketchPosition(left + column * across, top)));
    top += Math.max(...row.map(node => sketchSize(node).height)) + gap;
  }
  return { ...sketch, nodes: sketch.nodes.map(node => ({ ...node, ...places.get(node.id) })) };
}

export function groupSketch(sketch, groups) {
  const known = new Set(sketch.nodes.map(({ id }) => id));
  const used = groups.flatMap(({ nodes }) => nodes);
  if (new Set(used).size !== used.length || used.some(id => !known.has(id))) {
    throw new Error("The groups must use each existing item at most once.");
  }
  return tidySketch({ ...sketch, groups });
}

export function rewordSketch(sketch, texts) {
  const words = new Map(texts.map(({ id, text }) => [id, text]));
  return { ...sketch, nodes: sketch.nodes.map(node => ({ ...node, text: words.get(node.id) ?? node.text })) };
}

// Each change remembers the board from before it, so it can still be undone after a reload.
export function changeSketch(sketch, next, label, at = new Date().toISOString()) {
  return { ...parts(next), undo: { ...parts(sketch), label, at } };
}

export function undoSketch(sketch, earlier = null) {
  return sketch.undo ? { ...parts(sketch.undo), undo: earlier } : sketch;
}
