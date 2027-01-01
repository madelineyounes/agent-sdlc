import { coordinatorRequest } from "./api.mjs";
import { h } from "./dom.mjs";
import { clock } from "./format.mjs";
import { kinds as libraryKinds } from "./library.mjs";
import { saveProject } from "./projects.mjs";
import { save as remember, saved as remembered } from "./settings.mjs";
import { svg } from "./shell.mjs";
import {
  addSketchNodes, arrowLine, changeSketch, drawingItem, groupBounds, groupSketch, openSketch, removeSketchNodes,
  rewordSketch, sketchPosition, sketchSize, tidySketch, undoSketch,
} from "./sketch-state.mjs";

const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
const strokes = { ink: "Ink", coral: "Coral", green: "Green", blue: "Blue", purple: "Purple" };
const papers = { paper: "White", yellow: "Yellow", pink: "Pink", teal: "Teal", blue: "Blue" };
const noteColors = ["yellow", "pink", "teal", "blue"];
const shapes = {
  hand: "M7 10V4.500a1.200 1.200 0 0 1 2.400 0V9M9.400 9V3.500a1.200 1.200 0 0 1 2.400 0V9M11.800 9V4.500a1.200 1.200 0 0 1 2.400 0V11c0 3.500-2 6-5.200 6-2.300 0-3.500-1.200-4.600-3L3.600 11a1.200 1.200 0 0 1 2-1.300L7 11.500",
  select: "m5 3 11 5.500-5 1.700L9.300 15z",
  box: "M3.500 4.800c4.500-.6 8.600-.5 13 .1.4 3.400.3 6.800-.1 10.200-4.300.5-8.600.4-12.800-.1-.4-3.400-.4-6.800-.1-10.200z",
  ellipse: "M10 4c4 0 7 2.600 7 6s-3.200 6-7.200 5.900C5.800 15.800 3 13.300 3 10.100 3 6.600 6.200 4.100 10.400 4.300",
  arrow: "M4 16c3-3.200 6.500-6.800 11.500-11.300M10 4.600l5.600.1-.3 5.600",
  pencil: "m4 16 1-4 8.500-8.500 3 3L8 15zM11.500 5.500l3 3",
  text: "M4.500 5.200c3.700-.4 7.300-.4 11 0M10 5v10.500M7.500 15.600h5",
  note: "M4 4h12v7.500L11.500 16H4zM11.500 16v-4.500H16",
  library: "M4 3.500h3v13H4zM8.500 3.500h3v13h-3zM13 4.200l2.800-.7 2.400 12.400-2.800.7z",
  undo: "M7 5 4 8l3 3M4 8h7a4 4 0 0 1 0 8H8",
};
const zooms = [50, 75, 100, 125, 150];
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const words = ({ kind }) => !["library", "drawing"].includes(kind);

function shape(name, size = 20) {
  return svg("svg", { width: size, height: size, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", "stroke-width": 1.7,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, svg("path", { d: shapes[name] }));
}

// The board keeps its own state between repaints, so it is built once per page.
export function sketchBoard(context) {
  const project = context.project.id;
  let saved = { version: context.sketch?.version ?? 0, content: openSketch(context.sketch?.content) };
  let sketch = saved.content;
  let past = sketch.undo ? [sketch.undo] : [];
  let saving = false;
  let asking = false;
  let preview;
  let selected = [];
  let openedRoute;
  let tool = "select";
  let arrowFrom;
  let editing;
  let zoom = 100;
  let moved = { at: 0, ids: "" };
  const buttons = new Map();

  const error = h("p", { class: "alert-box", role: "alert" });
  const status = h("p", { class: "small board-status", role: "status" });
  const savedAt = h("span", {}, saved.version ? "Saved" : "Not saved yet");
  const lines = svg("svg", { class: "sketch-lines", "aria-hidden": "true" });
  const canvas = h("div", { class: "sketch-canvas", role: "group", "aria-label": "Sketch items" });
  const viewport = h("div", { class: "sketch-viewport", "data-scroll": "sketch" }, canvas);
  const spec = h("a", { class: "primary", href: "#specs", onclick: () => { context.local.fromNotes = specNotes(); } });

  // Tools
  const iconButton = (name, label, work) => h("button", { class: "tool", type: "button", title: label, "aria-label": label, onclick: work }, shape(name));
  const modes = Object.fromEntries([["hand", "Hand, pan the board"], ["select", "Select"], ["arrow", "Arrow"], ["pencil", "Pencil"]]
    .map(([name, label]) => [name, iconButton(name, label, () => use(name))]));
  const adder = (kind, label) => iconButton(kind, label, () => {
    const count = sketch.nodes.filter(node => node.kind === "note").length;
    addItem({ kind, text: label, ...(kind === "note" && { color: noteColors[Math.floor(count / 2) % noteColors.length] }) }, true);
  });
  const insert = iconButton("library", "Insert from Library", () => openLibrary(libraryBox.hidden));
  insert.setAttribute("aria-expanded", "false");
  const quickTidy = h("button", { class: "tool tidy-now", type: "button", onclick: tidyLayout }, "Tidy");
  const tools = h("div", { class: "card board-tools", role: "toolbar", "aria-label": "Drawing tools" },
    modes.hand, modes.select, adder("box", "Rectangle"), adder("ellipse", "Ellipse"), modes.arrow, modes.pencil,
    adder("text", "Text"), adder("note", "Sticky note"), insert, h("span", { class: "divider", "aria-hidden": "true" }), quickTidy);

  // Library
  const search = h("input", { type: "search", "aria-label": "Search the Library", placeholder: "Search the Library…", oninput: listLibrary });
  const found = h("ul", { class: "plain" });
  const libraryBox = h("div", { class: "card library-pick", role: "dialog", "aria-label": "Insert from Library", hidden: true,
    onkeydown: event => {
      if (event.key === "Escape") openLibrary(false);
      else if (event.key === "Enter" && event.target === search) {
        event.preventDefault();
        found.querySelector("button")?.click();
      }
    } }, search, h("p", { class: "small muted" }, "From your Library"), found, h("p", { class: "small muted" }, "Enter to insert · Esc to close"));

  // Style, zoom, and undo
  const styleButton = (name, value, label, className, text) => h("button", { class: className, type: "button", "aria-label": text ? null : label, title: label,
    "data-style": name, "data-value": value, onclick: () => commit(patch(selected, { [name]: value }), "Change the style") }, text);
  const swatches = (title, name, options, prefix) => h("div", { class: "row", role: "group", "aria-label": title }, h("span", { class: "muted" }, title),
    Object.entries(options).map(([value, label]) => styleButton(name, value, `${label} ${prefix}`, `swatch ${prefix}`)));
  const remove = h("button", { class: "tool-text", type: "button", onclick: removeSelected }, "Delete");
  const edges = ["sketchy", "neat"].map(value => h("button", { class: "tool-text", type: "button", "data-edges": value, onclick: () => {
    remember("edges", value);
    showEdges();
  } }, value === "neat" ? "Neat" : "Sketchy"));
  const styles = h("div", { class: "card board-styles", role: "toolbar", "aria-label": "Style of selected items" },
    swatches("Stroke", "stroke", strokes, "stroke"), swatches("Paper", "color", papers, "paper"),
    h("div", { class: "row", role: "group", "aria-label": "Fill" }, h("span", { class: "muted" }, "Fill"),
      styleButton("fill", "hatched", "Hatched", "tool-text", "Hatched"), styleButton("fill", "solid", "Solid", "tool-text", "Solid")),
    h("div", { class: "row", role: "group", "aria-label": "Edges" }, h("span", { class: "muted" }, "Edges"), edges), remove);
  const level = h("span", { "aria-live": "polite" }, "100%");
  const zoomBy = step => h("button", { class: "tool", type: "button", "aria-label": step < 0 ? "Zoom out" : "Zoom in", onclick: () => {
    zoom = zooms[Math.min(zooms.length - 1, Math.max(0, zooms.indexOf(zoom) + step))];
    level.textContent = `${zoom}%`;
    canvas.style.zoom = zoom / 100;
  } }, step < 0 ? "−" : "+");
  const undo = iconButton("undo", "Undo", undoLast);
  const view = h("div", { class: "card board-zoom", role: "toolbar", "aria-label": "Zoom and history" },
    zoomBy(-1), level, zoomBy(1), h("span", { class: "divider", "aria-hidden": "true" }), undo);

  // Tidy
  const layout = h("button", { class: "button", type: "button", onclick: tidyLayout }, "Tidy the layout");
  const group = h("button", { class: "button", type: "button", "aria-describedby": "tidy-ai-note", onclick: () => ask("group", group) }, "Group notes");
  const wording = h("button", { class: "button", type: "button", "aria-describedby": "tidy-ai-note", onclick: () => ask("wording", wording) }, "Clean up wording");
  const apply = h("button", { class: "primary", type: "button", onclick: () => {
    const { next, label } = preview;
    commit(next, label);
    undo.focus();
  } }, "Apply");
  const discard = h("button", { class: "button", type: "button", onclick: () => {
    const { from } = preview;
    preview = undefined;
    status.textContent = "Preview discarded.";
    render();
    from.focus();
  } }, "Discard");
  const previewText = h("div", {});
  const previewBox = h("div", { class: "stack", hidden: true }, h("div", { class: "preview-box" }, h("h3", {}, "Preview on the board"), previewText),
    h("div", { class: "row" }, apply, discard));
  const lastChange = h("p", { class: "small muted" });
  const tidy = h("section", { class: "card tidy", "aria-labelledby": "tidy-title" },
    h("h2", { id: "tidy-title" }, "Ask AI to tidy"),
    h("p", { class: "small muted" }, "AI works only on your notes. It never adds new ideas."),
    h("div", { class: "stack", role: "group", "aria-label": "What to tidy" }, layout, group, wording),
    h("p", { id: "tidy-ai-note", class: "small muted" }, "Group notes and Clean up wording send the item text to the configured OpenAI API. Tidy the layout stays on this computer."),
    previewBox, lastChange,
    h("p", { class: "small muted" }, h("strong", {}, "Keyboard: "), "Tab to an item, then use the arrow keys to move it. Hold Shift for bigger steps. ",
      "Press Enter to edit, Shift+Space to select more than one, or Delete to remove."));
  const links = h("ul", { class: "plain stack" });
  const connections = h("section", { class: "card", hidden: true, "aria-labelledby": "links-title" }, h("h3", { id: "links-title" }, "Selected item"), links);

  const root = h("div", { class: "board" },
    h("div", { class: "board-main" }, h("div", { class: "board-top" }, tools, libraryBox), error, viewport, h("div", { class: "board-bottom" }, styles, view), status),
    h("div", { class: "stack" }, tidy, connections));

  const byId = id => sketch.nodes.find(node => node.id === id);
  const patch = (ids, values) => ({ ...sketch, nodes: sketch.nodes.map(node => ids.includes(node.id) ? { ...node, ...values } : node) });
  const shift = (ids, dx, dy) => ({ ...sketch, nodes: sketch.nodes.map(node => ids.includes(node.id) ? { ...node, ...sketchPosition(node.x + dx, node.y + dy) } : node) });

  // The chosen items, or every note when none is chosen.
  function specNotes() {
    const chosen = sketch.nodes.filter(node => selected.includes(node.id) && words(node));
    return (chosen.length ? chosen : sketch.nodes.filter(({ kind }) => kind === "note")).map(({ text }) => text.replace(/\s+/g, " ").trim()).filter(Boolean);
  }

  function showEdges() {
    const neat = (remembered("edges") || (remembered("reduce") === "on" ? "neat" : "sketchy")) === "neat";
    root.dataset.edges = neat ? "neat" : "sketchy";
    for (const button of edges) button.setAttribute("aria-pressed", String(button.dataset.edges === root.dataset.edges));
  }

  function use(name) {
    tool = name;
    arrowFrom = undefined;
    canvas.dataset.tool = name;
    for (const [each, button] of Object.entries(modes)) button.setAttribute("aria-pressed", String(each === name));
    if (name === "arrow") status.textContent = "Choose the item the arrow starts from, then the item it points to.";
    if (name === "pencil") status.textContent = "Draw on the board. Choose Select when you finish.";
  }

  function select(ids) {
    selected = ids.filter(byId);
    for (const [id, button] of buttons) button.setAttribute("aria-pressed", String(selected.includes(id)));
    const nodes = selected.map(byId);
    for (const button of styles.querySelectorAll("[data-style]")) {
      button.disabled = !nodes.length;
      button.setAttribute("aria-pressed", String(nodes.length > 0 && nodes.every(node => node[button.dataset.style] === button.dataset.value)));
    }
    remove.disabled = !nodes.length;
    const count = specNotes().length;
    spec.textContent = count ? `Make spec from ${plural(count, "note")}` : context.spec?.latest ? "Open the spec" : "Write the spec";
    const [only] = nodes;
    const change = (text, next, label) => h("li", {}, h("button", { class: "link", type: "button", onclick: () => commit(next, label) }, text));
    const rows = nodes.length === 1 ? [
      ...sketch.edges.filter(({ from, to }) => [from, to].includes(only.id)).map(edge => change(
        edge.from === only.id ? `Remove arrow to ${byId(edge.to).text}` : `Remove arrow from ${byId(edge.from).text}`,
        { ...sketch, edges: sketch.edges.filter(other => other !== edge) }, "Remove an arrow")),
      ...sketch.groups.filter(each => each.nodes.includes(only.id)).map(each => change(`Ungroup ${each.name}`,
        { ...sketch, groups: sketch.groups.filter(other => other !== each) }, "Ungroup notes")),
    ] : [];
    links.replaceChildren(...rows);
    connections.hidden = !rows.length;
  }

  function place(element, node) {
    const { width, height } = sketchSize(node);
    Object.assign(element.style, { left: `${node.x}px`, top: `${node.y}px`, width: `${width}px`, height: `${height}px` });
  }

  function drawLines(board) {
    const nodes = new Map(board.nodes.map(node => [node.id, node]));
    const head = svg("marker", { id: "sketch-arrow", viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto" },
      svg("path", { d: "M0 0L10 5L0 10Z", fill: "currentColor", stroke: "none" }));
    lines.replaceChildren(head, ...board.edges.map(({ from, to }) =>
      svg("line", { ...arrowLine(nodes.get(from), nodes.get(to)), "marker-end": "url(#sketch-arrow)" })));
  }

  function groupFrames(board) {
    return board.groups.flatMap(each => {
      const box = groupBounds(board, each);
      const at = `left:${box.left - 16}px;top:${box.top - 36}px`;
      return [h("div", { class: "sketch-group", style: `${at};width:${box.right - box.left + 32}px;height:${box.bottom - box.top + 52}px` },
        h("span", {}, `${each.name} · AI`))];
    });
  }

  function connect(id) {
    if (!arrowFrom) {
      arrowFrom = id;
      select([id]);
      status.textContent = `Now choose the item ${byId(id).text} points to.`;
      return;
    }
    const edge = { from: arrowFrom, to: id };
    use("select");
    if (edge.from === id || sketch.edges.some(({ from, to }) => from === edge.from && to === id)) {
      status.textContent = "Those items are already joined, or are the same item.";
      return;
    }
    selected = [id];
    commit({ ...sketch, edges: [...sketch.edges, edge] }, "Add an arrow", id);
  }

  function face(node) {
    if (node.kind === "drawing") {
      const d = node.points.map(([x, y], index) => `${index ? "L" : "M"}${x} ${y}`).join("");
      return svg("svg", { width: "100%", height: "100%", overflow: "visible", "aria-hidden": "true" }, svg("path", { d: node.points.length === 1 ? `${d}h1` : d }));
    }
    if (node.kind !== "library") return node.text;
    const item = context.library.find(({ id }) => id === node.library);
    return [h("span", { class: "small row" }, shape("library", 13), `From Library${item ? ` · ${libraryKinds[item.kind]}` : ""}`),
      h("strong", {}, node.text), item?.detail && h("span", { class: "small" }, item.detail)];
  }

  function item(node) {
    let drag;
    let dragged = false;
    const button = h("button", { class: "sketch-node", type: "button", "data-kind": node.kind, "data-color": node.color, "data-stroke": node.stroke,
      "data-fill": node.fill, title: node.text, "aria-label": node.kind === "drawing" ? "Drawing" : null,
      onclick: event => {
        if (dragged) return;
        if (tool === "arrow") connect(node.id);
        else if (event.shiftKey) select(selected.includes(node.id) ? selected.filter(id => id !== node.id) : [...selected, node.id]);
        else select([node.id]);
      },
      ondblclick: () => tool === "select" && edit(node.id),
      onkeydown: event => {
        const direction = directions[event.key];
        if (event.key === "Enter" && tool === "select" && !event.shiftKey && words(node)) {
          event.preventDefault();
          edit(node.id);
        } else if (["Delete", "Backspace"].includes(event.key)) {
          event.preventDefault();
          if (!selected.includes(node.id)) selected = [node.id];
          removeSelected();
        } else if (direction) {
          event.preventDefault();
          const step = event.shiftKey ? 40 : 8;
          if (!selected.includes(node.id)) selected = [node.id];
          commit(shift(selected, direction[0] * step, direction[1] * step), "Move", node.id);
        }
      },
      onpointerdown: event => {
        dragged = false;
        if (event.button !== 0 || tool !== "select" || event.shiftKey) return;
        if (!selected.includes(node.id)) select([node.id]);
        drag = { x: event.clientX, y: event.clientY, id: event.pointerId };
        button.setPointerCapture(drag.id);
      },
      onpointermove: event => {
        if (drag?.id !== event.pointerId) return;
        const [dx, dy] = [event.clientX - drag.x, event.clientY - drag.y].map(value => value * 100 / zoom);
        if (!dragged && Math.hypot(dx, dy) < 4) return;
        dragged = true;
        drag.next = shift(selected, dx, dy);
        for (const each of drag.next.nodes) if (selected.includes(each.id)) place(buttons.get(each.id), each);
        drawLines(drag.next);
      },
      onpointerup: event => {
        if (drag?.id !== event.pointerId) return;
        const { next } = drag;
        drag = undefined;
        if (next) commit(next, "Move", node.id);
      },
      onpointercancel: () => {
        drag = undefined;
        render();
      },
    }, face(node));
    place(button, node);
    buttons.set(node.id, button);
    return button;
  }

  // Type straight onto the item. Enter or leaving it saves, and Escape does not.
  function edit(id) {
    const node = byId(id);
    if (!node || !words(node)) return;
    finishEdit?.();
    select([id]);
    const box = h("textarea", { class: "sketch-node", "data-kind": node.kind, "data-color": node.color, "data-stroke": node.stroke, maxlength: 400, "aria-label": "Item text" }, node.text);
    place(box, node);
    let done = false;
    const finish = (keep, focus) => {
      if (done) return;
      done = true;
      editing = undefined;
      const text = box.value.trim();
      if (keep && text && text !== node.text) commit(patch([id], { text }), "Edit the text", focus && id);
      else render(focus && id);
    };
    editing = finish;
    box.addEventListener("blur", () => finish(true));
    box.addEventListener("keydown", event => {
      if (event.key === "Escape") finish(false, true);
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        finish(true, true);
      }
    });
    buttons.get(id).replaceWith(box);
    box.focus();
    box.select();
  }

  function finishEdit() {
    editing?.(true);
  }

  function render(focus) {
    const visible = preview?.next ?? sketch;
    buttons.clear();
    canvas.replaceChildren(...groupFrames(visible), lines, ...visible.nodes.map(item));
    const sizes = visible.nodes.map(node => ({ ...node, ...sketchSize(node) }));
    canvas.style.minWidth = `${Math.max(760, ...sizes.map(({ x, width }) => x + width + 60))}px`;
    canvas.style.height = `${Math.max(560, ...sizes.map(({ y, height }) => y + height + 60))}px`;
    drawLines(visible);
    select(selected);
    const busy = Boolean(preview) || asking;
    for (const part of [canvas, tools, styles, view, layout, group, wording, connections]) part.inert = busy;
    previewBox.hidden = !preview;
    const texts = sketch.nodes.filter(words).length;
    quickTidy.disabled = layout.disabled = !sketch.nodes.length;
    group.disabled = texts < 2;
    wording.disabled = !texts;
    undo.disabled = !sketch.undo;
    lastChange.hidden = !sketch.undo;
    if (sketch.undo) lastChange.textContent = `Last change: ${sketch.undo.label}${sketch.undo.at ? ` at ${clock(sketch.undo.at)}` : ""}. You can undo it.`;
    if (focus) buttons.get(focus)?.focus();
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
      savedAt.textContent = `Saved ${clock(new Date().toISOString())}`;
      status.textContent = "Sketch saved.";
    } catch (failure) {
      sketch = saved.content;
      past = sketch.undo ? [sketch.undo] : [];
      status.textContent = "";
      error.textContent = `Your last change was not saved. ${failure.message}`;
      preview = undefined;
      render();
    } finally {
      saving = false;
    }
  }

  function show(next, focus) {
    error.textContent = "";
    status.textContent = "Saving sketch.";
    sketch = next;
    preview = undefined;
    render(focus);
    save();
  }

  function commit(next, label, focus) {
    const changed = changeSketch(sketch, next, label);
    // Holding an arrow key is one move, not one for each step.
    const ids = label === "Move" ? selected.join() : "";
    if (ids && ids === moved.ids && Date.now() - moved.at < 1000 && past.length) changed.undo = past.at(-1);
    else past = [...past.slice(-49), changed.undo];
    moved = { ids, at: Date.now() };
    show(changed, focus);
  }

  function undoLast() {
    const { label } = sketch.undo;
    past = past.slice(0, -1);
    moved = { at: 0, ids: "" };
    show(undoSketch(sketch, past.at(-1) ?? null));
    status.textContent = `Undid: ${label}.`;
    if (undo.disabled) layout.focus();
  }

  function addItem(added, startEditing = false) {
    try {
      use("select");
      const from = { x: viewport.scrollLeft * 100 / zoom + 40, y: viewport.scrollTop * 100 / zoom + 60 };
      const next = addSketchNodes(sketch, [added], { from });
      const { id } = next.nodes.at(-1);
      selected = [id];
      commit(next, "Add an item", id);
      buttons.get(id).scrollIntoView({ block: "nearest", inline: "nearest" });
      if (startEditing) edit(id);
    } catch (failure) {
      error.textContent = failure.message;
    }
  }

  function removeSelected() {
    const ids = selected;
    selected = [];
    commit(removeSketchNodes(sketch, ids), "Delete items");
    (buttons.values().next().value ?? modes.select).focus();
  }

  function listLibrary() {
    const wanted = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const items = context.library.filter(({ title, detail }) => wanted.every(word => `${title} ${detail}`.toLowerCase().includes(word))).slice(0, 8);
    found.replaceChildren(...(items.length ? items.map(each => h("li", {}, h("button", { class: "collection", type: "button", onclick: () => {
      openLibrary(false);
      addItem({ kind: "library", text: each.title, library: each.id });
    } }, h("strong", {}, each.title), h("span", { class: "small muted" }, libraryKinds[each.kind]))))
      : [h("li", { class: "small muted" }, context.library.length ? "Nothing matches." : "Your Library is empty.")]));
  }

  function openLibrary(open) {
    libraryBox.hidden = !open;
    insert.setAttribute("aria-expanded", String(open));
    if (open) {
      search.value = "";
      listLibrary();
      search.focus();
    } else insert.focus();
  }

  function offer(next, label, from, ...text) {
    preview = { next, label, from };
    previewText.replaceChildren(...text);
    status.textContent = "Preview ready. Apply or discard it.";
    render();
    apply.focus();
  }

  function tidyLayout(event) {
    error.textContent = "";
    offer(tidySketch(sketch), "Tidy the layout", event.currentTarget, h("p", { class: "small" }, "Only positions change. Your note text is unchanged."));
  }

  async function ask(action, from) {
    asking = true;
    error.textContent = "";
    status.textContent = "Asking AI.";
    render();
    const nodes = sketch.nodes.filter(words).map(({ id, text }) => ({ id, text }));
    let failed = "";
    try {
      // Grouping needs two cards; the coordinator checks both.
      const { groups, texts } = await coordinatorRequest("/api/sketch-layout", { action, nodes });
      asking = false;
      if (groups?.length) {
        const loose = nodes.length - groups.reduce((sum, each) => sum + each.nodes.length, 0);
        offer(groupSketch(sketch, groups), "Group notes", from, h("ul", {}, groups.map(each => h("li", {}, `${each.name}: ${plural(each.nodes.length, "note")}`)),
          loose > 0 && h("li", {}, `${plural(loose, "note")} ${loose === 1 ? "stays" : "stay"} ungrouped`)), h("p", { class: "small" }, "Your note text is unchanged."));
      } else if (texts) {
        const changed = texts.filter(({ id, text }) => byId(id).text !== text);
        if (changed.length) {
          offer(rewordSketch(sketch, changed), "Clean up wording", from, h("ul", {}, changed.map(({ id, text }) => h("li", {}, h("del", {}, byId(id).text), " ", h("ins", {}, text)))),
            h("p", { class: "small" }, "Nothing moves."));
        } else status.textContent = "The wording needs no changes.";
      } else status.textContent = "AI found no groups in these notes.";
    } catch (failure) {
      failed = failure.message;
    }
    asking = false;
    if (preview) return;
    render();
    if (failed) status.textContent = "";
    error.textContent = failed;
    from.focus();
  }

  // Pan, draw, or clear the selection on the board itself.
  let stroke;
  canvas.addEventListener("pointerdown", event => {
    if (event.button !== 0 || (tool !== "hand" && event.target.closest(".sketch-node"))) return;
    if (tool === "select") return select([]);
    if (tool === "arrow") return;
    event.preventDefault();
    canvas.setPointerCapture(event.pointerId);
    stroke = { id: event.pointerId, x: event.clientX, y: event.clientY, left: viewport.scrollLeft, top: viewport.scrollTop, points: [], line: svg("path", { class: "drawing-now" }) };
    if (tool === "pencil") lines.append(stroke.line);
  });
  canvas.addEventListener("pointermove", event => {
    if (stroke?.id !== event.pointerId) return;
    if (tool === "hand") return viewport.scrollTo(stroke.left + stroke.x - event.clientX, stroke.top + stroke.y - event.clientY);
    const box = canvas.getBoundingClientRect();
    const point = [(event.clientX - box.left) * 100 / zoom, (event.clientY - box.top) * 100 / zoom];
    const last = stroke.points.at(-1);
    if (last && Math.hypot(point[0] - last[0], point[1] - last[1]) < 3) return;
    stroke.points.push(point);
    stroke.line.setAttribute("d", stroke.points.map(([x, y], index) => `${index ? "L" : "M"}${x} ${y}`).join(""));
  });
  const finishStroke = event => {
    if (stroke?.id !== event.pointerId) return;
    const { points, line } = stroke;
    stroke = undefined;
    line.remove();
    if (tool !== "pencil" || event.type !== "pointerup" || points.length < 2) return;
    addItem(drawingItem(points));
    use("pencil");
  };
  canvas.addEventListener("pointerup", finishStroke);
  canvas.addEventListener("pointercancel", finishStroke);
  root.addEventListener("keydown", event => {
    if (event.target.matches("input, textarea")) return;
    if (event.key === "Escape") use("select");
    if (event.key.toLowerCase() === "z" && (event.ctrlKey || event.metaKey) && !event.shiftKey && !undo.disabled && !preview && !asking) {
      event.preventDefault();
      undoLast();
    }
  });

  use("select");
  showEdges();
  render();
  return {
    root, spec, savedAt,
    addNotes(notes) {
      const items = notes.split(/\r?\n/).filter(line => line.trim()).map(note => ({ kind: "note", text: note.trim().slice(0, 400) }));
      if (!items.length) return "Write some notes first.";
      try {
        const next = addSketchNodes(sketch, items);
        selected = [];
        commit(next, "Add notes");
        return "";
      } catch (failure) {
        return failure.message;
      }
    },
    refresh() {
      const target = context.route?.[1];
      if (target && openedRoute !== context.route && buttons.has(target)) {
        selected = [target];
        requestAnimationFrame(() => buttons.get(target)?.scrollIntoView({ block: "nearest", inline: "nearest" }));
      }
      openedRoute = context.route;
      select(selected);
    },
  };
}
