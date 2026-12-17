import { coordinatorRequest } from "./coordinator-api.mjs";
import { loadProject, saveProject } from "./projects.mjs";
import { addSketchNodes, emptySketch, previewSketchLayout, sketchPosition, undoSketchLayout } from "./sketch-state.mjs";

const svgNamespace = "http://www.w3.org/2000/svg";
const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

function drawConnections(svg, nodes, edges) {
  const byId = new Map(nodes.map(node => [node.id, node]));
  svg.replaceChildren(...edges.map(({ from, to }) => {
    const first = byId.get(from);
    const second = byId.get(to);
    const line = document.createElementNS(svgNamespace, "line");
    for (const [name, value] of Object.entries({
      x1: first.x + 85, y1: first.y + 36, x2: second.x + 85, y2: second.y + 36,
    })) line.setAttribute(name, value);
    return line;
  }));
}

export function openSketch(project, saved = { version: 0, content: emptySketch }) {
  const find = id => document.querySelector(`#sketch-${id}`);
  const add = find("add");
  const canvas = find("canvas");
  const connectors = find("connections");
  const editor = find("item-editor");
  const target = find("connector-target");
  const listed = find("item-links");
  const cleanup = find("cleanup");
  const previewActions = find("preview");
  const status = find("status");
  const error = find("error");
  let sketch = saved.content;
  let saving = false;
  let preview;
  let selected;
  let asking = false;
  const buttons = new Map();

  function select(id) {
    selected = id;
    const node = sketch.nodes.find(item => item.id === id);
    editor.hidden = !node;
    for (const [key, button] of buttons) button.setAttribute("aria-pressed", String(key === id));
    if (!node) return;
    editor.elements.text.value = node.text;
    const outgoing = sketch.edges.filter(edge => edge.from === id);
    const destinations = new Set(outgoing.map(edge => edge.to));
    const other = sketch.nodes.filter(item => item.id !== id && !destinations.has(item.id));
    target.replaceChildren(...other.map(item => new Option(item.text, item.id)));
    find("connect").disabled = !other.length;
    listed.replaceChildren(...outgoing.map(edge => {
      const item = document.createElement("li");
      const remove = document.createElement("button");
      const linked = sketch.nodes.find(candidate => candidate.id === edge.to);
      remove.type = "button";
      remove.className = "text-button";
      remove.textContent = `Remove connector to ${linked.text}`;
      remove.addEventListener("click", () => commit({
        ...sketch, edges: sketch.edges.filter(candidate => candidate !== edge), undo: null,
      }));
      item.append(remove);
      return item;
    }));
  }

  function writePosition(button, node) {
    button.style.left = `${node.x}px`;
    button.style.top = `${node.y}px`;
  }

  function changeNode(patch) {
    return {
      ...sketch, undo: null,
      nodes: sketch.nodes.map(node => node.id === selected ? { ...node, ...patch } : node),
    };
  }

  function canvasButton(node) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sketch-node";
    button.dataset.kind = node.kind;
    button.textContent = node.text;
    button.title = node.text;
    writePosition(button, node);
    button.addEventListener("click", () => select(node.id));
    button.addEventListener("keydown", event => {
      const direction = directions[event.key];
      if (!direction) return;
      event.preventDefault();
      select(node.id);
      const step = event.shiftKey ? 40 : 8;
      commit(changeNode(sketchPosition(node.x + direction[0] * step, node.y + direction[1] * step)), node.id);
    });

    let drag;
    button.addEventListener("pointerdown", event => {
      if (event.button !== 0) return;
      select(node.id);
      drag = { x: event.clientX, y: event.clientY, id: event.pointerId };
      button.setPointerCapture(drag.id);
    });
    button.addEventListener("pointermove", event => {
      if (!drag || drag.id !== event.pointerId) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.position && Math.hypot(dx, dy) < 4) return;
      drag.position = sketchPosition(node.x + dx, node.y + dy);
      writePosition(button, drag.position);
      drawConnections(connectors, changeNode(drag.position).nodes, sketch.edges);
    });
    button.addEventListener("pointerup", event => {
      if (!drag || drag.id !== event.pointerId) return;
      const position = drag.position;
      drag = undefined;
      if (position) commit(changeNode(position), node.id);
    });
    button.addEventListener("pointercancel", () => {
      drag = undefined;
      render();
    });
    buttons.set(node.id, button);
    return button;
  }

  function render(focus) {
    const visible = preview ?? sketch;
    buttons.clear();
    canvas.replaceChildren(connectors, ...visible.nodes.map(canvasButton));
    canvas.style.height = `${Math.max(320, ...visible.nodes.map(node => node.y + 88))}px`;
    drawConnections(connectors, visible.nodes, visible.edges);
    select(selected);
    canvas.inert = Boolean(preview) || asking;
    add.inert = canvas.inert;
    editor.inert = canvas.inert;
    cleanup.inert = canvas.inert;
    previewActions.hidden = !preview;
    find("grid").disabled = !sketch.nodes.length;
    find("ai").disabled = sketch.nodes.length < 2;
    find("undo").disabled = !sketch.undo;
    buttons.get(focus)?.focus();
  }

  // Show each change at once and save one at a time, so quick moves all count.
  async function save() {
    if (saving) return;
    saving = true;
    try {
      while (sketch !== saved.content) {
        const content = sketch;
        const { version } = await saveProject({ action: "sketch", project, version: saved.version, content });
        saved = { version, content };
      }
      status.textContent = "Sketch saved.";
    } catch (failure) {
      sketch = saved.content;
      status.textContent = "";
      error.textContent = `Your last change was not saved. ${failure.message}`;
      preview = undefined;
      render();
    } finally {
      saving = false;
    }
  }

  function commit(next, focus) {
    error.textContent = "";
    status.textContent = "Saving sketch.";
    sketch = next;
    preview = undefined;
    render(focus);
    save();
  }

  function addItems(items) {
    try {
      const next = addSketchNodes(sketch, items);
      selected = next.nodes.at(-1).id;
      commit(next, selected);
      buttons.get(selected)?.scrollIntoView({ block: "nearest", inline: "nearest" });
    } catch (failure) {
      error.textContent = failure.message;
    }
  }

  for (const button of add.querySelectorAll("[data-sketch-kind]")) {
    button.addEventListener("click", () => {
      const kind = button.dataset.sketchKind;
      addItems([{ kind, text: button.textContent.slice(4) }]);
    });
  }
  find("import").addEventListener("click", async () => {
    try {
      const notes = (await loadProject(project)).brainstorm?.content.notes ?? "";
      const items = notes.split(/\r?\n/).filter(line => line.trim()).map(text => ({ kind: "note", text }));
      if (items.length) addItems(items);
      else status.textContent = "Save brainstorm notes before adding them.";
    } catch (failure) {
      error.textContent = failure.message;
    }
  });
  editor.addEventListener("submit", event => {
    event.preventDefault();
    const text = editor.elements.text.value;
    if (text.trim()) commit(changeNode({ text }));
    else error.textContent = "Enter a label or note for this item.";
  });
  find("remove").addEventListener("click", () => {
    const id = selected;
    selected = undefined;
    commit({
      nodes: sketch.nodes.filter(node => node.id !== id),
      edges: sketch.edges.filter(edge => edge.from !== id && edge.to !== id),
      undo: null,
    });
  });
  find("connect").addEventListener("click", () => {
    if (!target.value) return;
    commit({ ...sketch, edges: [...sketch.edges, { from: selected, to: target.value }], undo: null });
  });
  find("grid").addEventListener("click", () => {
    preview = previewSketchLayout(sketch);
    status.textContent = "Layout preview.";
    error.textContent = "";
    render();
    find("apply").focus();
  });
  find("ai").addEventListener("click", async () => {
    asking = true;
    error.textContent = "";
    status.textContent = "Preparing AI layout.";
    render();
    try {
      const { order } = await coordinatorRequest("/api/sketch-layout", {
        nodes: sketch.nodes.map(({ id, text }) => ({ id, text })),
      });
      preview = previewSketchLayout(sketch, order);
      status.textContent = "AI layout preview.";
    } catch (failure) {
      status.textContent = "";
      error.textContent = failure.message;
    } finally {
      asking = false;
      render();
      find(preview ? "apply" : "ai").focus();
    }
  });
  find("apply").addEventListener("click", () => commit(preview));
  find("discard").addEventListener("click", () => {
    preview = undefined;
    status.textContent = "";
    render();
    find("grid").focus();
  });
  find("undo").addEventListener("click", () => commit(undoSketchLayout(sketch)));
  render();
}
