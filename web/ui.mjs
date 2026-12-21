import { coordinatorRequest } from "./api.mjs";
import { choice, field, h } from "./dom.mjs";
import { emptyState } from "./shell.mjs";
import { frameId, onColour, parseLines, photoTheme, readability } from "./uispec.mjs";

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

function revisionNote(latest, project) {
  const specs = `/prototype/plan.html?${new URLSearchParams({ project: project.id })}#spec-title`;
  return latest.rationale === null
    ? h("p", { class: "note pink" }, `Revision ${latest.number} is a draft. Agents get its frames once you approve it in `, h("a", { href: specs }, "Specs"), ".")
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
      if (location.hash === "#ui/theme") context.paint();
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

function gallery(context, latest) {
  const frames = latest.frames;
  return [
    frames.length
      ? h("ul", { class: "frames plain" }, frames.map(frame => h("li", {},
        h("a", { class: "frame-card", href: `#ui/frame/${frame.id}`, "aria-label": `Edit ${frame.name}` },
          h("strong", {}, frame.name), phone(frame, latest.theme),
          h("span", { class: "row" }, frame.criteria.map(key => h("span", { class: "pill" }, key)))))))
      : h("p", { class: "muted" }, "No frames yet. A frame sketches one screen and links it to the criteria it meets."),
    h("p", {}, h("a", { class: "primary", href: "#ui/frame/new" }, "Add a frame")),
  ];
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
    return { id, name, criteria: values.getAll("criteria").map(String).sort(byNumber), lines: String(values.get("lines")) };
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
      h("fieldset", { class: "stack" }, h("legend", {}, "Acceptance criteria this screen meets"),
        criteria.length
          ? criteria.map(([id, text]) => choice("checkbox", "criteria", id, [h("strong", {}, id), ` ${text}`], frame.criteria.includes(id)))
          : h("p", { class: "muted" }, "The criteria have no IDs yet. Save the spec in Specs to number them.")),
      field("Layout", h("textarea", { name: "lines", rows: 9, maxlength: 4000 }, frame.lines), help),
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

function option(context, latest, theme) {
  const problems = readability(theme);
  const chosen = JSON.stringify(theme) === JSON.stringify(latest.theme);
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
  const group = (title, items, empty) => h("section", { class: "stack", "aria-label": title }, h("h3", {}, title),
    items.length ? h("ul", { class: "theme-options plain" }, items.map(theme => option(context, latest, theme))) : h("p", { class: "muted" }, empty));
  return [
    h("section", { class: "card stack", "aria-labelledby": "theme-now" },
      h("h2", { id: "theme-now" }, latest.theme ? `App theme: ${latest.theme.name}` : "No theme chosen yet"),
      latest.theme && [swatches(latest.theme), h("p", { class: "small muted" }, `Type: ${latest.theme.font} · Corners: ${latest.theme.corners} px · ${latest.theme.source || "Your own"}`)],
      latest.theme && h("button", { class: "button", type: "button", onclick: () => check(context, latest.frames, null, "remove the theme").catch(context.fail) }, "Remove theme")),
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
    group("From a library", themes.starters, ""),
  ];
}

export function uiView(context) {
  const { spec, project, route: [, part, key] } = context;
  const latest = spec?.latest;
  const title = "UI specs";
  if (!latest?.criteria) {
    const specs = `/prototype/plan.html?${new URLSearchParams({ project: project.id })}#spec-title`;
    return { title, body: [emptyState("Write acceptance criteria first", "Each frame links to the criteria it meets, so the spec needs criteria before frames.",
      h("a", { class: "primary", href: specs }, "Open Specs"))] };
  }
  const current = part === "theme" ? "theme" : "frames";
  const body = part === "theme" ? themePage(context, latest) : part === "frame" ? [editor(context, latest, key)] : gallery(context, latest);
  return {
    title, lead: "Sketch the screens of the app you are building, and choose its look.",
    note: `Revision ${latest.number} · ${latest.rationale === null ? "draft" : "approved"}`,
    tabs: tabs(current, latest.frames.length),
    body: [revisionNote(latest, project), pending(context), ...body],
  };
}
