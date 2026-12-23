import { importBrowserProjects, newProject, removeImportedProjects, saveProject } from "./projects.mjs";
import { coordinatorRequest } from "./api.mjs";
import { field, h } from "./dom.mjs";
import { attachForm } from "./plan.mjs";
import { appearanceCard } from "./settings.mjs";
import { cleanLogo, logo } from "./shell.mjs";

const find = id => document.querySelector(`#${id}`);
const open = (id, view = "roadmap") => `/web/project.html?${new URLSearchParams({ project: id })}#${view}`;
let shown = "";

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
    const { projects } = await coordinatorRequest("/api/overview");
    find("failure").textContent = "";
    // Replacing unchanged links could swallow the click that focused the window.
    if (JSON.stringify(projects) === shown) return;
    shown = JSON.stringify(projects);
    list("projects", projects.map(project => h("li", {}, h("a", { class: "project-row", href: open(project.id, project.revision || !project.repository ? "roadmap" : "plan") },
      h("span", { class: "initial", "aria-hidden": "true" }, project.name.slice(0, 1).toUpperCase()),
      h("span", {}, h("strong", {}, project.name), h("br"), h("span", { class: "small muted" },
        [project.repository.replace(/^https:\/\/github\.com\//i, "") || "No repository yet", stage(project)].join(" · ")))))), "No saved projects yet.");
    list("waiting", projects.flatMap(project => project.needs.map(need => h("li", {},
      h("a", { class: "card pick", href: needLink(project, need) }, h("strong", {}, need.title), h("span", { class: "small muted" }, `${project.name} · ${need.detail}`))))), "Nothing needs you.");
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
find("browser-projects").querySelector("button").addEventListener("click", () => {
  removeImportedProjects(localStorage);
  importProjects();
});
addEventListener("focus", show);
await importProjects();
await show();
if (location.hash) document.querySelector(location.hash === "#attach" ? "#attach input" : "#appearance")?.focus();
