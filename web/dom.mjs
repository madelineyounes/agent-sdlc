// Build an element. Text children are never parsed as HTML.
export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter(child => child || child === 0));
  return node;
}

export function webLink(url, text, props = {}) {
  const safe = /^https?:\/\//.test(url);
  return safe ? h("a", { href: url, rel: "noreferrer", ...props }, text) : h("span", {}, text);
}

export function field(label, control, hint) {
  return h("label", { class: "field" }, label, hint && h("span", { class: "hint" }, hint), control);
}

export function facts(rows) {
  return h("dl", { class: "facts" }, rows.filter(([, value]) => value).map(
    ([name, value]) => [h("dt", {}, name), h("dd", {}, value)]));
}

export function choice(type, name, value, label, checked) {
  return h("label", { class: "choice" }, h("input", { type, name, value, checked }), h("span", {}, label));
}

const toggles = ["checkbox", "radio"];
const controls = "input[name], textarea[name], select[name]";

function fieldKey(control) {
  const form = control.closest("[data-key]");
  const several = toggles.includes(control.type);
  return form && control.name ? [form.dataset.key, control.name, several ? control.value : ""].join("|") : "";
}

function changed(control) {
  if (toggles.includes(control.type)) return control.checked !== control.defaultChecked;
  if (control.tagName === "SELECT") {
    const usual = [...control.options].find(option => option.defaultSelected) ?? control.options[0];
    return control.value !== (usual?.value ?? "");
  }
  return control.value !== control.defaultValue;
}

function focusKey(node) {
  const label = node.getAttribute("aria-label") ?? node.textContent.trim().slice(0, 80);
  return node.id || fieldKey(node) || `${node.tagName}|${node.getAttribute("href") ?? ""}|${label}`;
}

const focusable = "a, button, input, select, textarea, summary, [tabindex]";

// Swap in a fresh view without losing what the builder is typing, reading, or focused on.
export function replaceView(root, nodes, finished = "") {
  const typed = new Map();
  for (const control of root.querySelectorAll(controls)) {
    const key = fieldKey(control);
    if (key && changed(control) && control.closest("[data-key]").dataset.key !== finished) {
      typed.set(key, toggles.includes(control.type) ? control.checked : control.value);
    }
  }
  const opened = new Map([...root.querySelectorAll("details[data-key]")].map(view => [view.dataset.key, view.open]));
  const scrolled = new Map([...root.querySelectorAll("[data-scroll]")]
    .map(view => [view.dataset.scroll, [view.scrollLeft, view.scrollTop]]));
  const active = root.contains(document.activeElement) ? document.activeElement : null;
  const focus = active && focusKey(active);
  let caret = null;
  try { caret = active?.selectionStart ?? null; } catch { /* This control has no caret. */ }

  const previews = [...root.querySelectorAll("iframe[data-preview-key]")];
  if (previews.length && typeof root.moveBefore === "function") {
    const old = [...root.childNodes];
    root.append(...nodes);
    for (const preview of previews) {
      const next = [...root.querySelectorAll("iframe[data-preview-key]")].find(frame => !previews.includes(frame)
        && frame.dataset.previewKey === preview.dataset.previewKey && frame.src === preview.src && frame.getAttribute("sandbox") === preview.getAttribute("sandbox"));
      if (next) {
        preview.className = next.className;
        next.parentNode.moveBefore(preview, next);
        next.remove();
      }
    }
    old.forEach(node => node.remove());
  } else root.replaceChildren(...nodes);
  for (const control of root.querySelectorAll(controls)) {
    const key = fieldKey(control);
    if (!typed.has(key)) continue;
    if (toggles.includes(control.type)) control.checked = typed.get(key);
    else control.value = typed.get(key);
    control.dispatchEvent(new Event("input", { bubbles: true }));
  }
  for (const view of root.querySelectorAll("details[data-key]")) {
    if (opened.has(view.dataset.key)) view.open = opened.get(view.dataset.key);
  }
  for (const view of root.querySelectorAll("[data-scroll]")) {
    const [left, top] = scrolled.get(view.dataset.scroll) ?? [0, 0];
    view.scrollTo(left, top);
  }
  const next = focus && [...root.querySelectorAll(focusable)].find(node => focusKey(node) === focus);
  if (next) {
    next.focus({ preventScroll: true });
    try { if (caret !== null) next.setSelectionRange(caret, caret); } catch { /* No caret here either. */ }
  }
  return Boolean(next);
}
