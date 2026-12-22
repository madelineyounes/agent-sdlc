import { coordinatorRequest } from "./api.mjs";
import { field, h } from "./dom.mjs";
import { checkBrainstorm, saveProject } from "./projects.mjs";
import { svg } from "./shell.mjs";
import { addSketchNodes, emptySketch, previewSketchLayout, sketchPosition, undoSketchLayout } from "./sketch-state.mjs";

const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

export function brainstormContent(context) {
  return context.brainstorm?.content ?? { notes: "", sources: [] };
}

// Notes and sources are saved together, so Brainstorm and Research share this.
export async function saveBrainstorm(context, change, finished = "") {
  const content = checkBrainstorm({ ...brainstormContent(context), ...change });
  const { version } = await saveProject({
    action: "brainstorm", project: context.project.id, version: context.brainstorm?.version ?? 0, content,
  });
  context.brainstorm = { version, content };
  context.say("Saved");
  context.paint(finished);
}

function drawConnections(lines, nodes, edges) {
  const byId = new Map(nodes.map(node => [node.id, node]));
  lines.replaceChildren(...edges.map(({ from, to }) => {
    const [first, second] = [byId.get(from), byId.get(to)];
    return svg("line", { x1: first.x + 85, y1: first.y + 36, x2: second.x + 85, y2: second.y + 36 });
  }));
}

// The canvas keeps its own state between repaints, so it is built once per page.
function sketchBoard(context) {
  const project = context.project.id;
  let saved = context.sketch ?? { version: 0, content: emptySketch };
  let sketch = saved.content;
  let saving = false;
  let preview;
  let selected;
  let asking = false;
  const buttons = new Map();
  const status = h("p", { class: "small", role: "status" });
  const error = h("p", { class: "alert-box", role: "alert" });
  const lines = svg("svg", { class: "sketch-lines", "aria-hidden": "true" });
  const canvas = h("div", { class: "sketch-canvas", role: "group", "aria-label": "Sketch items" });
  const text = h("textarea", { name: "text", rows: 2, maxlength: 400, required: true });
  const target = h("select", { name: "target" });
  const connect = h("button", { class: "button", type: "button" }, "Add connector");
  const listed = h("ul", { class: "plain stack", "aria-label": "Outgoing connectors" });
  const editor = h("form", { class: "card form", hidden: true, "aria-labelledby": "sketch-item-title" },
    h("h3", { id: "sketch-item-title" }, "Selected item"),
    field("Text", text),
    h("div", { class: "row" }, h("button", { class: "button" }, "Save text"),
      h("button", { class: "button", type: "button", onclick: remove }, "Remove item")),
    field("Connect to", target), connect, listed);
  const grid = h("button", { class: "button", type: "button" }, "Tidy the layout");
  const ai = h("button", { class: "button", type: "button", "aria-describedby": "sketch-ai-note" }, "Ask AI to tidy");
  const undo = h("button", { class: "button", type: "button" }, "Undo layout");
  const apply = h("button", { class: "primary", type: "button" }, "Apply layout");
  const discard = h("button", { class: "button", type: "button" }, "Discard preview");
  const previewBox = h("div", { class: "preview-box", hidden: true },
    h("strong", {}, "Preview on the board"), h("p", { class: "small" }, "Only positions change. Your note text is unchanged."),
    h("div", { class: "row" }, apply, discard));
  const adders = ["note", "box", "ellipse"].map(kind => h("button", {
    class: "button", type: "button", onclick: () => addItems([{ kind, text: kind[0].toUpperCase() + kind.slice(1) }]),
  }, `Add ${kind}`));
  const fromNotes = h("button", { class: "button", type: "button", onclick: addNotes }, "Add saved notes");
  const library = h("select", { "aria-label": "Insert from Library" },
    h("option", { value: "" }, context.library.length ? "Insert from Library" : "Library is empty"),
    context.library.map(item => h("option", { value: item.id }, item.title)));
  library.disabled = !context.library.length;
  library.addEventListener("change", () => {
    const item = context.library.find(({ id }) => id === library.value);
    library.value = "";
    if (item) addItems([{ kind: "box", text: `From Library: ${item.title}` }]);
  });
  const tools = h("div", { class: "card toolbar row", role: "toolbar", "aria-label": "Add to the board" }, adders, fromNotes, library);
  const tidy = h("section", { class: "card tidy", "aria-labelledby": "tidy-title" },
    h("h2", { id: "tidy-title" }, "Ask AI to tidy"),
    h("p", { id: "sketch-ai-note", class: "small muted" }, "AI works only on your notes and never adds new ideas. Asking AI sends the item text to the configured OpenAI API."),
    h("div", { class: "stack" }, grid, ai), previewBox, undo, status,
    h("p", { class: "small muted" }, h("strong", {}, "Keyboard: "), "Tab to an item, then use the arrow keys to move it. Hold Shift for bigger steps. Press Enter to edit it."));

  function select(id) {
    selected = id;
    const node = sketch.nodes.find(item => item.id === id);
    editor.hidden = !node;
    for (const [key, button] of buttons) button.setAttribute("aria-pressed", String(key === id));
    if (!node) return;
    text.value = node.text;
    const outgoing = sketch.edges.filter(edge => edge.from === id);
    const destinations = new Set(outgoing.map(edge => edge.to));
    const other = sketch.nodes.filter(item => item.id !== id && !destinations.has(item.id));
    target.replaceChildren(...other.map(item => new Option(item.text, item.id)));
    connect.disabled = !other.length;
    listed.replaceChildren(...outgoing.map(edge => {
      const linked = sketch.nodes.find(candidate => candidate.id === edge.to);
      return h("li", {}, h("button", { class: "link", type: "button", onclick: () => commit({
        ...sketch, edges: sketch.edges.filter(candidate => candidate !== edge), undo: null,
      }) }, `Remove connector to ${linked.text}`));
    }));
  }

  const place = (button, node) => Object.assign(button.style, { left: `${node.x}px`, top: `${node.y}px` });
  const changeNode = patch => ({
    ...sketch, undo: null, nodes: sketch.nodes.map(node => node.id === selected ? { ...node, ...patch } : node),
  });

  function item(node) {
    let drag;
    const button = h("button", { class: "sketch-node", type: "button", "data-kind": node.kind, title: node.text,
      onclick: () => select(node.id),
      onkeydown: event => {
        if (event.key === "Enter") {
          event.preventDefault();
          select(node.id);
          text.focus();
          return;
        }
        const direction = directions[event.key];
        if (!direction) return;
        event.preventDefault();
        select(node.id);
        const step = event.shiftKey ? 40 : 8;
        commit(changeNode(sketchPosition(node.x + direction[0] * step, node.y + direction[1] * step)), node.id);
      },
      onpointerdown: event => {
        if (event.button !== 0) return;
        select(node.id);
        drag = { x: event.clientX, y: event.clientY, id: event.pointerId };
        button.setPointerCapture(drag.id);
      },
      onpointermove: event => {
        if (drag?.id !== event.pointerId) return;
        const [dx, dy] = [event.clientX - drag.x, event.clientY - drag.y];
        if (!drag.position && Math.hypot(dx, dy) < 4) return;
        drag.position = sketchPosition(node.x + dx, node.y + dy);
        place(button, drag.position);
        drawConnections(lines, changeNode(drag.position).nodes, sketch.edges);
      },
      onpointerup: event => {
        if (drag?.id !== event.pointerId) return;
        const { position } = drag;
        drag = undefined;
        if (position) commit(changeNode(position), node.id);
      },
      onpointercancel: () => {
        drag = undefined;
        render();
      },
    }, node.text);
    place(button, node);
    buttons.set(node.id, button);
    return button;
  }

  function render(focus) {
    const visible = preview ?? sketch;
    buttons.clear();
    canvas.replaceChildren(lines, ...visible.nodes.map(item));
    canvas.style.height = `${Math.max(360, ...visible.nodes.map(node => node.y + 88))}px`;
    drawConnections(lines, visible.nodes, visible.edges);
    select(selected);
    const busy = Boolean(preview) || asking;
    for (const part of [canvas, tools, editor, grid, ai, undo]) part.inert = busy;
    previewBox.hidden = !preview;
    grid.disabled = !sketch.nodes.length;
    ai.disabled = sketch.nodes.length < 2;
    undo.disabled = !sketch.undo;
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
        context.sketch = saved;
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

  function addNotes() {
    const notes = brainstormContent(context).notes;
    const items = notes.split(/\r?\n/).filter(line => line.trim()).map(note => ({ kind: "note", text: note.slice(0, 400) }));
    if (items.length) addItems(items);
    else status.textContent = "Save some notes below before adding them.";
  }

  function remove() {
    const id = selected;
    selected = undefined;
    commit({
      nodes: sketch.nodes.filter(node => node.id !== id),
      edges: sketch.edges.filter(edge => edge.from !== id && edge.to !== id),
      undo: null,
    });
  }

  editor.addEventListener("submit", event => {
    event.preventDefault();
    if (text.value.trim()) commit(changeNode({ text: text.value }), selected);
    else error.textContent = "Enter a label or note for this item.";
  });
  connect.addEventListener("click", () => {
    if (target.value) commit({ ...sketch, edges: [...sketch.edges, { from: selected, to: target.value }], undo: null });
  });
  grid.addEventListener("click", () => {
    preview = previewSketchLayout(sketch);
    status.textContent = "Layout preview.";
    error.textContent = "";
    render();
    apply.focus();
  });
  ai.addEventListener("click", async () => {
    asking = true;
    error.textContent = "";
    status.textContent = "Preparing AI layout.";
    render();
    try {
      const { order } = await coordinatorRequest("/api/sketch-layout", { nodes: sketch.nodes.map(({ id, text: label }) => ({ id, text: label })) });
      preview = previewSketchLayout(sketch, order);
      status.textContent = "AI layout preview.";
    } catch (failure) {
      status.textContent = "";
      error.textContent = failure.message;
    } finally {
      asking = false;
      render();
      (preview ? apply : ai).focus();
    }
  });
  apply.addEventListener("click", () => commit(preview));
  discard.addEventListener("click", () => {
    preview = undefined;
    status.textContent = "";
    render();
    grid.focus();
  });
  undo.addEventListener("click", () => commit(undoSketchLayout(sketch)));
  render();
  return h("div", { class: "board" },
    h("div", { class: "stack" }, tools, error,
      h("div", { class: "sketch-viewport", "data-scroll": "sketch" }, canvas),
      h("p", { class: "small muted" }, "Drag items, or move a focused item with the arrow keys.")),
    h("div", { class: "stack" }, tidy, editor));
}

function notesCard(context) {
  const { notes } = brainstormContent(context);
  return h("form", { class: "card form", "data-key": "notes", "aria-labelledby": "notes-title", onsubmit: async event => {
    event.preventDefault();
    try {
      await saveBrainstorm(context, { notes: event.target.elements.notes.value }, "notes");
    } catch (failure) {
      context.fail(failure);
    }
  } },
  h("h2", { id: "notes-title" }, "Your notes"),
  field("Notes", h("textarea", { name: "notes", rows: 6 }, notes), "One idea per line. Add saved notes puts each line on the board."),
  h("button", { class: "primary" }, "Save notes"));
}

export function brainstormView(context) {
  context.local.board ??= sketchBoard(context);
  return {
    title: "Brainstorm",
    mat: true,
    lead: "Notes and a sketch. Nothing here is a commitment until it reaches the spec.",
    actions: [h("a", { class: "primary", href: "#specs" }, context.spec?.latest ? "Open the spec" : "Write the spec")],
    body: [context.local.board, notesCard(context)],
  };
}
