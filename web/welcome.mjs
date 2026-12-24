import { importBrowserProjects, newProject, removeImportedProjects, saveProject } from "./projects.mjs";
import { editorLink } from "./agents.mjs";
import { coordinatorRequest } from "./api.mjs";
import { field, h } from "./dom.mjs";
import { attachForm } from "./plan.mjs";
import { appearanceCard, save, saved } from "./settings.mjs";
import { cleanLogo, logo } from "./shell.mjs";

const find = id => document.querySelector(`#${id}`);
const open = (id, view = "roadmap") => `/web/project.html?${new URLSearchParams({ project: id })}#${view}`;
let shown = "";
let startup = new URLSearchParams(location.search).get("startup") === "1";

function stage({ revision, drafted, tasks, done }) {
  if (tasks) return `${done} of ${tasks} tasks done`;
  if (revision) return `Spec revision ${revision} approved`;
  return drafted ? "Spec draft" : "Brainstorm";
}

function needLink(project, need) {
  if (need.kind === "spec") return open(project.id, "specs");
  return open(project.id, `${need.kind === "merge" ? "merge" : "needs"}/${need.task}`);
}

function list(target, items, empty) {
  find(target).replaceChildren(...(items.length ? items : [h("li", { class: "muted" }, empty)]));
}

async function show() {
  try {
    const { projects, proposals } = await coordinatorRequest("/api/overview");
    if (startup) {
      startup = false;
      const lastProject = projects.find(project => project.id === saved("lastProject"));
      if (saved("showWelcome", "on") === "off" && lastProject) {
        location.replace(open(lastProject.id, saved("lastView", "overview")));
        return;
      }
      history.replaceState(null, "", `/web/index.html${location.hash}`);
    }
    find("failure").textContent = "";
    // Replacing unchanged links could swallow the click that focused the window.
    const data = JSON.stringify({ projects, proposals });
    if (data === shown) return;
    shown = data;
    list("projects", projects.map(project => h("li", {}, h("a", { class: "project-row", href: open(project.id, project.revision || !project.repository ? "roadmap" : "plan") },
      h("span", { class: "initial", "aria-hidden": "true" }, project.name.slice(0, 1).toUpperCase()),
      h("span", {}, h("strong", {}, project.name), h("br"), h("span", { class: "small muted" },
        [project.repository.replace(/^https:\/\/github\.com\//i, "") || "No repository yet", stage(project)].join(" · ")),
      project.last_activity && h("span", { class: "small muted" }, "Last agent activity: ", h("time", { datetime: project.last_activity }, new Date(project.last_activity).toLocaleString())))),
      project.checkout && editorLink(project.checkout, `Open ${project.name} in VS Code`))), "No saved projects yet.");
    list("waiting", [...projects.flatMap(project => project.needs.map(need => h("li", {},
      h("a", { class: "card pick", href: needLink(project, need) }, h("strong", {}, need.title), h("span", { class: "small muted" }, `${project.name} · ${need.detail}`))))),
      ...proposals.map(item => h("li", {}, h("a", { class: "card pick", href: "/web/library.html" }, h("strong", {}, item.title), h("span", { class: "small muted" }, "Library proposal"))))], "Nothing needs you.");
    list("running", projects.filter(({ running }) => running).map(project => h("li", {},
      h("a", { href: open(project.id, "agents") }, `${project.running} ${project.running === 1 ? "attempt" : "attempts"} in ${project.name}`))), "No attempts are running.");
  } catch (error) {
    find("failure").textContent = error instanceof TypeError ? "Arachne is not answering. Saved work is safe. Start it again and reload." : error.message;
  }
}

function importText({ name, kept, error }) {
  if (error) return `${name} was not copied. ${error}`;
  if (kept.length) return `${name} was copied, but the coordinator already had a different ${kept.join(" and ")} and kept its own.`;
  return `${name} was copied.`;
}

async function importProjects() {
  let results = [];
  try {
    results = await importBrowserProjects(localStorage);
  } catch {
    // A browser that blocks storage has no older projects to copy.
  }
  const section = find("browser-projects");
  section.hidden = !results.length;
  section.querySelector("ul").replaceChildren(...results.map(result => h("li", {}, importText(result))));
  section.querySelector("button").hidden = results.every(({ error }) => error);
}

function startForm() {
  const error = h("p", { class: "alert-box", role: "alert" });
  return h("form", { class: "card form", id: "new-project", "aria-labelledby": "new-title", onsubmit: async event => {
    event.preventDefault();
    try {
      const { project } = await saveProject({ action: "create", project: newProject(Object.fromEntries(new FormData(event.target))) });
      const github = event.target.elements.github.checked;
      location.assign(open(project.id, github ? "repository" : "brainstorm"));
    } catch (failure) {
      error.textContent = failure.message;
    }
  } },
  h("h3", { id: "new-title" }, "New project"),
  field("Project name", h("input", { name: "name", required: true, maxlength: 120 })),
  h("label", { class: "choice" }, h("input", { type: "checkbox", name: "github" }), h("span", {}, "Also create its repository on GitHub")),
  h("p", { class: "small muted" }, "Start with notes and a sketch."), error, h("button", { class: "primary" }, "Create project"));
}

find("brand").prepend(cleanLogo(32));
find("brand").prepend(Object.assign(logo({ small: true }), { style: "width: 36px" }));
find("hero").append(logo());
find("start").append(startForm(), attachForm(async body => {
  const { project } = await coordinatorRequest("/api/plan", body);
  location.assign(open(project.id, "plan"));
}));
find("appearance").append(appearanceCard());
find("show-welcome").checked = saved("showWelcome", "on") === "on";
find("show-welcome").addEventListener("change", event => save("showWelcome", event.target.checked ? "on" : "off"));
const shortcuts = { n: "#new-project input", o: "#projects a", r: "#attach input" };
addEventListener("keydown", event => {
  if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.target.closest?.("input, textarea, select, button, a, [contenteditable]")) return;
  const selector = shortcuts[event.key.toLowerCase()];
  const target = selector && document.querySelector(selector);
  if (target) { event.preventDefault(); target.focus(); }
});
find("browser-projects").querySelector("button").addEventListener("click", () => {
  removeImportedProjects(localStorage);
  importProjects();
});
addEventListener("focus", show);
await importProjects();
await show();
const target = { "#attach": "#attach input", "#new-project": "#new-project input", "#appearance": "#appearance" }[location.hash];
if (target) document.querySelector(target)?.focus();
