import { h } from "./dom.mjs";

const icons = {
  overview: "M3 9l7-6 7 6v8H3zM8 17v-5h4v5",
  research: "M9 3a6 6 0 1 0 0 12 6 6 0 0 0 0-12M13.500 13.500 17 17",
  repository: "M5 3h9l2 2v12H5zM8 3v14M10 8h3M10 11h3",
  brainstorm: "M3 3h6v6H3zM11 11h6v6h-6zM9 6h3a2 2 0 0 1 2 2v3",
  specs: "M5 3h7l3 3v11H5zM8 9h4M8 12h4",
  ui: "M6 2h8v16H6zM8 5h4M8 14h4M8 9h4",
  plan: "M4 4h12M4 8h12M4 12h7M4 16h7",
  roadmap: "M3 4h4v12H3zM8 4h4v8H8zM13 4h4v10h-4z",
  merge: "M3 16h14M5 16V8l5-4 5 4v8M8.5 16v-4h3v4",
  agents: "M3 5h14v10H3zM7 9l2 1.5L7 12M11 12h2",
  build: "M3 17h14M5 17V9h4v8M11 17V5h4v12M6.500 12h1M12.500 9h1",
  needs: "M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14M10 6.5v4M10 13.5v.01",
  learn: "M2 8l8-4 8 4-8 4zM6 10v4c2 2 6 2 8 0v-4",
  library: "M4 4h3v12H4zM8 4h3v12H8zM12 5l3-1 3 12-3 1z",
  settings: "M10 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6M10 2v3M10 15v3M2 10h3M15 10h3M4.500 4.500l2 2M13.500 13.500l2 2M15.500 4.500l-2 2M6.500 13.500l-2 2",
};
const legs = "M20.500 15C13 5 7 10 5 19M19 23C10 14 4 22 3 32M20 32C11 26 6 34 6 45M24 41C16 37 13 46 14 58";

export function svg(tag, attributes, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function icon(name) {
  return svg("svg", {
    width: 18, height: 18, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor",
    "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
  }, svg("path", { d: icons[name] }));
}

// Two inks for the sidebar and Welcome, one ink for empty and resting states.
export function logo({ one = false, small = false } = {}) {
  const name = ["logo", one && "one", small && "small"].filter(Boolean).join(" ");
  return h("span", { class: name, "aria-hidden": "true" }, h("i", { class: "pink" }), h("i", { class: "ink" }));
}

// Halftone dots blur at small sizes, so a drawn version is used there instead.
export function cleanLogo(size = 44) {
  const stroke = { fill: "none", stroke: "currentColor", "stroke-width": 4, "stroke-linecap": "round" };
  return svg("svg", { class: "clean-logo", width: size, height: size, viewBox: "0 0 64 64", "aria-hidden": "true" },
    svg("path", { d: legs, ...stroke }),
    svg("path", { d: legs, transform: "matrix(-1 0 0 1 64 0)", ...stroke }),
    svg("path", { d: "M32 7C22 7 17.500 15 18.500 25C19.500 36 24 47 32 47C40 47 44.500 36 45.500 25C46.500 15 42 7 32 7Z", fill: "currentColor" }),
    svg("path", { class: "face", d: "M32 14C29 20 24 21.500 23.500 27C23.500 35.500 27.500 43 32 43C36.500 43 40.500 35.500 40.500 27C40 21.500 35 20 32 14Z" }));
}

export function projectEditorUrl(checkout, repository) {
  if (!checkout) return "vscode://vscode.git/clone?url=" + encodeURIComponent(repository);
  const path = checkout.replaceAll("\\", "/").replace(/^\//, "");
  const drive = /^[a-z]:\//i.test(path) ? path.slice(0, 2) : "";
  const encoded = path.slice(drive.length).split("/").map(encodeURIComponent).join("/");
  return `vscode://file/${drive}${encoded}`;
}

export function sidebar(project, active, { running = 0, needs = 0, ready = 0, hosts = [], checkout = "" } = {}) {
  const query = `?${new URLSearchParams({ project: project.id })}`;
  const workspace = view => `/web/project.html${query}#${view}`;
  const item = (key, text, href, count, style = "") => h("li", {}, h("a",
    { href, "aria-current": key === active && "page" },
    icon(key), text, count > 0 && h("span", { class: `count ${style}` }, count)));
  const group = (title, ...items) => h("div", {}, h("h2", {}, title), h("ul", {}, items));
  return h("nav", { class: "sidebar", "aria-label": "Project" },
    h("a", { class: "brand", href: "/web/index.html" }, logo({ small: true }), cleanLogo(), "Arachne"),
    h("a", { class: "project", href: "/web/index.html", "aria-label": `${project.name}. Switch project` },
      h("span", { class: "initial", "aria-hidden": "true" }, project.name.slice(0, 1).toUpperCase()),
      h("span", {}, h("strong", {}, project.name), h("br"), h("span", { class: "small muted" }, "Switch project"))),
    h("ul", {}, item("overview", "Overview", workspace("overview"))),
    group("Plan",
      item("plan", "Existing plan", workspace("plan")),
      item("brainstorm", "Brainstorm", workspace("brainstorm")),
      item("research", "Research", workspace("research")),
      item("specs", "Specs", workspace("specs")),
      item("ui", "UI specs", workspace("ui")),
      item("roadmap", "Roadmap", workspace("roadmap"))),
    group("Make",
      item("build", "Build", workspace("build")),
      item("agents", "Agents", workspace("agents"), running),
      item("merge", "Ready to merge", workspace("merge"), ready),
      item("repository", "Repository and CI", workspace("repository"))),
    group("Decide and learn",
      item("needs", "Needs you", workspace("needs"), needs, "alert"),
      item("learn", "Learn", workspace("learn"))),
    group("Across projects", item("library", "Library", workspace("library"))),
    hosts.length > 0 && group("Hosts", hosts.map(([name, attempts]) =>
      h("li", {}, h("strong", {}, name), attempts.length ? attempts.map(({ id, title }) =>
        h("a", { href: workspace("agents/" + id) }, title)) : h("span", {}, "Idle")))),
    (checkout || project.repository) && h("a", { href: projectEditorUrl(checkout, project.repository) }, checkout ? "Open project in VS Code" : "Clone in VS Code"),
    h("ul", {}, item("settings", "Settings", workspace("settings"))));
}

export function emptyState(title, text, ...actions) {
  return h("div", { class: "empty" }, logo({ one: true }), h("h2", {}, title), h("p", {}, text),
    h("div", { class: "row" }, actions));
}

export function loadingState() {
  const block = width => h("div", { class: "block", style: `width: ${width}` });
  return h("div", { class: "card stack" }, h("p", { class: "visually-hidden", role: "status" }, "Loading"),
    block("40%"), block("90%"), block("75%"), block("85%"));
}
