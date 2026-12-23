import { coordinatorRequest } from "./api.mjs";
import { choice, field, h } from "./dom.mjs";
import { emptyState } from "./shell.mjs";
import { frameGroups, frameId, framePosition, moveFrame, onColour, parseLines, photoTheme, readability, reorderFrame } from "./uispec.mjs";

const url = "/api/ui";
const fonts = { system: "system-ui, sans-serif", serif: "Georgia, serif", rounded: "ui-rounded, system-ui, sans-serif", mono: "ui-monospace, monospace" };
const plain = { name: "No theme yet", page: "#ffffff", text: "#1a1a1a", primary: "#1a1a1a", accent: "#666666", line: "#dddddd", font: "system", corners: 8 };
const sample = { name: "Sample", criteria: [], lines: "# A screen\nName: Milk\n- Eggs | 6 days\n! A notice\n[Save]" };
const help = "One line each: # heading, [button], Label: value, - item | detail, ! notice. Anything else is text.";
const byNumber = (a, b) => Number(a.slice(3)) - Number(b.slice(3));

function tabs(current, count) {
  return h("nav", { class: "tabs", "aria-label": "UI spec views" },
    h("a", { href: "#ui", "aria-current": current === "frames" && "page" }, `Frames · ${count}`),
    h("a", { href: "#ui/theme", "aria-current": current === "theme" && "page" }, "Theme"));
}

// Draw a frame as a phone screen in a theme.
export function phone(frame, theme = plain) {
  const look = theme ?? plain;
  const style = [["page", look.page], ["text", look.text], ["primary", look.primary], ["on", onColour(look.primary)],
    ["accent", look.accent], ["line", look.line], ["corners", `${look.corners}px`], ["font", fonts[look.font]]]
    .map(([name, value]) => `--f-${name}:${value}`).join(";");
  const parts = parseLines(frame.lines).map(({ kind, text, value }) => ({
    heading: () => h("strong", { class: "f-heading" }, text),
    button: () => h("span", { class: "f-button" }, text),
    notice: () => h("span", { class: "f-notice" }, text),
    row: () => h("span", { class: "f-row" }, h("span", {}, text), value && h("span", { class: "f-value" }, value)),
    field: () => h("span", { class: "f-field" }, h("span", { class: "f-label" }, text), h("span", {}, value)),
    text: () => h("span", {}, text),
  })[kind]());
  return h("div", { class: "phone", style, role: "img", "aria-label": `${frame.name} screen in ${look.name}` },
    parts.length ? parts : h("span", { class: "f-label" }, "No layout yet"));
}

function revisionNote(latest) {
  return latest.rationale === null
    ? h("p", { class: "note pink" }, `Revision ${latest.number} is a draft. Agents get its frames once you approve it in `, h("a", { href: "#specs" }, "Specs"), ".")
    : h("p", { class: "note" }, `Revision ${latest.number} is approved. Agents get these frames with their tasks.`);
}

// Show which tasks an edit affects. Nothing is saved until the builder says so.
async function check(context, frames, theme, label) {
  const latest = context.spec.latest;
  const { tasks } = await context.request(url, { action: "affects", revision: latest.number, frames, theme });
  context.uiPending = { frames, theme, label, tasks, revision: latest.number, where: location.hash };
  context.paint();
  document.querySelector("#ui-pending-title")?.focus();
}

function pending(context) {
  const edit = context.uiPending;
  if (!edit || edit.revision !== context.spec.latest.number || edit.where !== location.hash) return null;
  const save = async event => {
    event.currentTarget.disabled = true;
    try {
      context.spec = await context.request(url, { action: "save", revision: edit.revision, frames: edit.frames, theme: edit.theme });
      context.uiPending = null;
      context.say(`Saved to spec revision ${context.spec.latest.number}`);
      if (location.hash === "#ui/theme" || location.hash === "#ui") context.paint();
      else context.go("ui");
    } catch (failure) {
      event.currentTarget.disabled = false;
      context.fail(failure);
    }
  };
  return h("section", { class: "card pending", "aria-labelledby": "ui-pending-title" },
    h("h2", { id: "ui-pending-title", tabindex: -1 }, `Before you save: ${edit.label}`),
    edit.tasks.length
      ? [h("p", {}, `This changes the screens for ${edit.tasks.length === 1 ? "1 task" : `${edit.tasks.length} tasks`}. Each will ask for review when the revision is approved.`),
        h("ul", {}, edit.tasks.map(task => h("li", {}, task.title, h("span", { class: "small muted" }, ` · ${task.criteria.join(", ")}`))))]
      : h("p", {}, "No unfinished task uses these criteria yet, so no work changes."),
    h("div", { class: "row" },
      h("button", { class: "primary", type: "button", onclick: save }, "Save to the spec draft"),
      h("button", { class: "button", type: "button", onclick: () => { context.uiPending = null; context.paint(); } }, "Cancel")));
}

function canvas(context, latest, name, frames) {
  const positions = frames.map(framePosition);
  const width = Math.max(792, ...positions.map(({ x }) => x + 264));
  const height = Math.max(500, ...positions.map(({ y }) => y + 500));
  const change = (updated, label) => check(context, updated, latest.theme, label).catch(context.fail);
  const cards = frames.map((frame, index) => {
    const position = positions[index];
    const place = (x, y) => change(moveFrame(latest.frames, frame.id, x, y), `move ${frame.name}`);
    let drag;
    const card = h("li", { class: "frame-board-card", style: `left:${position.x}px; top:${position.y}px` },
      h("div", { class: "row spread" }, h("span", { class: "small muted" }, `Step ${index + 1}`),
        h("button", { class: "button frame-drag", type: "button", "aria-label": `Move ${frame.name}`, title: "Drag or use arrow keys",
          onpointerdown: event => {
            if (event.button !== 0) return;
            drag = { x: event.clientX, y: event.clientY };
            event.currentTarget.setPointerCapture(event.pointerId);
          },
          onpointermove: event => {
            if (!drag) return;
            card.style.left = `${Math.max(0, Math.min(width - 250, position.x + event.clientX - drag.x))}px`;
            card.style.top = `${Math.max(0, Math.min(height - 400, position.y + event.clientY - drag.y))}px`;
          },
          onpointerup: () => {
            if (!drag) return;
            drag = null;
            const x = Number.parseFloat(card.style.left), y = Number.parseFloat(card.style.top);
            if (x !== position.x || y !== position.y) place(x, y);
          },
          onpointercancel: () => { drag = null; card.style.left = `${position.x}px`; card.style.top = `${position.y}px`; },
          onkeydown: event => {
            const delta = { ArrowLeft: [-24, 0], ArrowRight: [24, 0], ArrowUp: [0, -24], ArrowDown: [0, 24] }[event.key];
            if (!delta) return;
            event.preventDefault();
            place(position.x + delta[0], position.y + delta[1]);
          } }, "Move")),
      h("a", { class: "frame-card", href: `#ui/frame/${frame.id}`, "aria-label": `Edit ${frame.name}` },
        h("strong", {}, frame.name), phone(frame, latest.theme), h("span", { class: "row" }, frame.criteria.map(key => h("span", { class: "pill" }, key)))),
      h("div", { class: "row" }, h("button", { class: "button small", type: "button", disabled: index === 0,
        "aria-label": `Move ${frame.name} earlier`, onclick: () => change(reorderFrame(latest.frames, frame.id, -1), `reorder ${frame.name}`) }, "Earlier"),
      h("button", { class: "button small", type: "button", disabled: index === frames.length - 1,
        "aria-label": `Move ${frame.name} later`, onclick: () => change(reorderFrame(latest.frames, frame.id, 1), `reorder ${frame.name}`) }, "Later")));
    return card;
  });
  return h("section", { class: "stack frame-flow", "aria-label": name || "Unassigned frames" },
    h("h2", {}, name || "Unassigned frames"),
    h("div", { class: "frame-canvas-scroll", "data-scroll": `frames-${name}` },
      h("ol", { class: "plain frame-canvas", style: `width:${width}px; height:${height}px` }, cards)));
}

function gallery(context, latest) {
  return [h("p", { class: "small muted" }, "Name a flow in the frame editor. Drag a Move button or use its arrow keys. Earlier and Later change a flow's step order."),
    latest.frames.length ? frameGroups(latest.frames).map(([name, frames]) => canvas(context, latest, name, frames))
      : h("p", { class: "muted" }, "No frames yet. A frame sketches one screen and links it to the criteria it meets."),
    h("p", {}, h("a", { class: "primary", href: "#ui/frame/new" }, "Add a frame"))];
}

function editor(context, latest, key) {
  const frame = latest.frames.find(item => item.id === key) ?? { id: "", name: "", criteria: [], lines: "" };
  const criteria = Object.entries(Object.fromEntries((latest.criteria.match(/AC-\d+:[^\n]*/g) ?? [])
    .map(line => [line.slice(0, line.indexOf(":")), line.slice(line.indexOf(":") + 1).trim()])));
  const formKey = `frame-${frame.id || "new"}`;
  const preview = h("div", { class: "frame-preview" }, phone(frame, latest.theme));
  const read = form => {
    const values = new FormData(form);
    const name = String(values.get("name")).trim();
    const others = latest.frames.filter(item => item.id !== frame.id);
    const id = frame.id || frameId(name, others.map(item => item.id));
    return { ...frame, id, name, flow: String(values.get("flow")).trim(), criteria: values.getAll("criteria").map(String).sort(byNumber), lines: String(values.get("lines")) };
  };
  const submit = async event => {
    event.preventDefault();
    const edited = read(event.currentTarget);
    const frames = frame.id ? latest.frames.map(item => (item.id === frame.id ? edited : item)) : [...latest.frames, edited];
    await check(context, frames, latest.theme, frame.id ? `edit ${edited.name}` : `add ${edited.name}`).catch(context.fail);
  };
  const remove = async () => {
    await check(context, latest.frames.filter(item => item.id !== frame.id), latest.theme, `remove ${frame.name}`).catch(context.fail);
  };
  const changed = event => {
    // A repaint restores typed text with untrusted input events. Only a real edit
    // makes the checked changes out of date.
    if (event.isTrusted) {
      context.uiPending = null;
      document.querySelector(".pending")?.remove();
    }
    preview.replaceChildren(phone(read(event.currentTarget), latest.theme));
  };
  return h("div", { class: "frame-editor" },
    h("form", { class: "card stack", "data-key": formKey, oninput: changed, onsubmit: submit, "aria-labelledby": "frame-title" },
      h("h2", { id: "frame-title" }, frame.id ? `Edit ${frame.name}` : "New frame"),
      field("Screen name", h("input", { name: "name", required: true, maxlength: 80, value: frame.name })),
      field("Flow name (optional)", h("input", { name: "flow", maxlength: 80, value: frame.flow ?? "", list: "frame-flows" })),
      h("datalist", { id: "frame-flows" }, frameGroups(latest.frames).filter(([name]) => name).map(([name]) => h("option", { value: name }))),
      h("fieldset", { class: "stack" }, h("legend", {}, "Acceptance criteria this screen meets"),
        criteria.length
          ? criteria.map(([id, text]) => choice("checkbox", "criteria", id, [h("strong", {}, id), ` ${text}`], frame.criteria.includes(id)))
          : h("p", { class: "muted" }, "The criteria have no IDs yet. Save the spec in Specs to number them.")),
      field("Layout", h("textarea", { name: "lines", rows: 9, maxlength: 4000 }, frame.lines), help),
      field("Insert Library component", h("select", { onchange: event => {
        const component = context.library.find(item => item.id === event.target.value && item.kind === "component");
        if (!component) return;
        const lines = event.currentTarget.form.elements.lines;
        const text = [lines.value.trimEnd(), component.detail].filter(Boolean).join("\n");
        if (text.length > 4000) { context.fail(new Error("This component would exceed the frame's 4,000 character limit.")); return; }
        lines.value = text;
        event.currentTarget.value = "";
        context.uiPending = null;
        document.querySelector(".pending")?.remove();
        preview.replaceChildren(phone(read(lines.form), latest.theme));
      } }, h("option", { value: "" }, "Choose a saved component"), context.library.filter(item => item.kind === "component").map(item => h("option", { value: item.id }, item.title))),
      "Copies its lines into this frame."),
      h("div", { class: "row" },
        h("button", { class: "primary", type: "submit" }, "Check what this changes"),
        frame.id && h("button", { class: "button", type: "button", onclick: remove }, "Remove frame"),
        h("a", { href: "#ui" }, "Back to frames"))),
    h("div", { class: "stack" }, h("h2", {}, "Preview"), preview));
}

function swatches(theme) {
  return h("ul", { class: "theme-colours plain" }, ["page", "text", "primary", "accent", "line"].map(name =>
    h("li", {}, h("i", { style: `background:${theme[name]}` }), h("span", {}, name), h("code", {}, theme[name]))));
}

// Preview a theme on the frame with the most in it, so more of the look shows.
function busiest(frames) {
  return [...frames].sort((a, b) => parseLines(b.lines).length - parseLines(a.lines).length)[0];
}

function sameTheme(theme, other) {
  return Boolean(other && Object.keys(theme).every(key => theme[key] === other[key]));
}

function option(context, latest, theme) {
  const problems = readability(theme);
  const chosen = sameTheme(theme, latest.theme);
  return h("li", { class: "card theme-option" },
    phone(busiest(latest.frames) ?? sample, theme),
    h("div", {}, h("strong", {}, theme.name), h("br"), h("span", { class: "small muted" }, theme.source || "Your own")),
    problems.map(text => h("p", { class: "small problem" }, text)),
    chosen ? h("span", { class: "pill pass" }, "In the spec")
      : h("button", { class: "button", type: "button", onclick: () => check(context, latest.frames, theme, `use the ${theme.name} theme`).catch(context.fail) }, "Use this theme"));
}

async function loadThemes(context, description = "") {
  const query = new URLSearchParams({ project: context.project.id, description });
  const found = await coordinatorRequest(`${url}?${query}`);
  context.uiThemes = { ...found, photos: context.uiThemes?.photos ?? [] };
  context.paint();
}

function readPhoto(context) {
  return event => {
    const [file] = event.currentTarget.files;
    if (!file) return;
    const image = new Image();
    const address = URL.createObjectURL(file);
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 64;
      const pen = canvas.getContext("2d");
      pen.drawImage(image, 0, 0, 64, 64);
      URL.revokeObjectURL(address);
      const theme = photoTheme(pen.getImageData(0, 0, 64, 64).data, file.name);
      if (!theme) return context.fail(new Error("That picture has no colours to use."));
      context.uiThemes.photos = [theme, ...context.uiThemes.photos].slice(0, 3);
      context.say(`Made a theme from ${file.name}`);
      return context.paint();
    };
    image.onerror = () => context.fail(new Error("That file could not be read as a picture."));
    image.src = address;
  };
}

function themePage(context, latest) {
  const themes = context.uiThemes;
  if (!themes) {
    loadThemes(context).catch(context.fail);
    return [h("p", { class: "muted", role: "status" }, "Finding themes")];
  }
  const describe = async event => {
    event.preventDefault();
    await loadThemes(context, new FormData(event.currentTarget).get("description")).catch(context.fail);
  };
  const saveTheme = async () => {
    try {
      const { items, proposals } = await coordinatorRequest("/api/library", { action: "add", item: { kind: "theme", title: latest.theme.name, url: "", detail: JSON.stringify(latest.theme) } });
      Object.assign(context, { library: items, proposals });
      context.uiThemes.library = items.filter(item => item.kind === "theme").map(item => JSON.parse(item.detail));
      context.say("Theme saved to Library");
      context.paint();
    } catch (error) { context.fail(error); }
  };
  const savedTheme = latest.theme && themes.library.some(theme => sameTheme(theme, latest.theme));
  const group = (title, items, empty) => h("section", { class: "stack", "aria-label": title }, h("h3", {}, title),
    items.length ? h("ul", { class: "theme-options plain" }, items.map(theme => option(context, latest, theme))) : h("p", { class: "muted" }, empty));
  return [
    h("section", { class: "card stack", "aria-labelledby": "theme-now" },
      h("h2", { id: "theme-now" }, latest.theme ? `App theme: ${latest.theme.name}` : "No theme chosen yet"),
      latest.theme && [swatches(latest.theme), h("p", { class: "small muted" }, `Type: ${latest.theme.font} · Corners: ${latest.theme.corners} px · ${latest.theme.source || "Your own"}`)],
      latest.theme && h("div", { class: "row" }, savedTheme ? h("span", { class: "pill pass" }, "Saved to Library")
        : h("button", { class: "button", type: "button", onclick: saveTheme }, "Save theme to Library"),
      h("button", { class: "button", type: "button", onclick: () => check(context, latest.frames, null, "remove the theme").catch(context.fail) }, "Remove theme"))),
    h("p", { class: "muted" }, "Arachne makes options. Nothing changes until you choose one and save it to the spec draft."),
    h("div", { class: "row add-theme" },
      field("A photo", h("input", { type: "file", accept: "image/*", onchange: readPhoto(context) }), "Arachne takes the common colours from it, on this computer."),
      h("form", { class: "row", onsubmit: describe, "data-key": "describe" },
        field("A description", h("input", { name: "description", maxlength: 200, placeholder: "Warm and playful" }), "Say how it should feel."),
        h("button", { class: "button", type: "submit" }, "Make theme options"))),
    themes.note && h("p", { class: "small muted", role: "status" }, themes.note),
    group("From a photo", themes.photos, "Choose a photo to make a theme from it."),
    group("From your description", themes.described, "Describe the feel to get options."),
    group("Used before", themes.earlier, "No other project has a theme yet."),
    group("From your Library", themes.library, "Save a chosen theme to use it in another project."),
    group("Starter themes", themes.starters, ""),
  ];
}

export function uiView(context) {
  const { spec, route: [, part, key] } = context;
  const latest = spec?.latest;
  const title = "UI specs";
  if (!latest?.criteria) {
    return { title, body: [emptyState("Write acceptance criteria first", "Each frame links to the criteria it meets, so the spec needs criteria before frames.",
      h("a", { class: "primary", href: "#specs" }, "Open Specs"))] };
  }
  const current = part === "theme" ? "theme" : "frames";
  const proposal = context.uiPending;
  const gallerySpec = proposal?.revision === latest.number && proposal.where === location.hash ? { ...latest, frames: proposal.frames } : latest;
  const body = part === "theme" ? themePage(context, latest) : part === "frame" ? [editor(context, latest, key)] : gallery(context, gallerySpec);
  return {
    title, lead: "Sketch the screens of the app you are building, and choose its look.",
    note: `Revision ${latest.number} · ${latest.rationale === null ? "draft" : "approved"}`,
    tabs: tabs(current, latest.frames.length),
    body: [revisionNote(latest), pending(context), ...body],
  };
}
