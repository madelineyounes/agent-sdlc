import { createProject, listProjects, readProject } from "./projects.mjs";

const form = document.querySelector("#new-project");
const error = document.querySelector("#project-error");
const status = document.querySelector("#project-list-status");
const list = document.querySelector("#project-list");

function projectUrl(id) {
  return `?${new URLSearchParams({ project: id })}`;
}

function showProjects() {
  try {
    const projects = listProjects(window.localStorage);
    list.replaceChildren(...projects.map((project) => {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = projectUrl(project.id);
      link.textContent = project.name;
      item.append(link);
      if (project.repository) {
        const source = document.createElement("small");
        source.textContent = project.repository;
        item.append(source);
      }
      return item;
    }));
    status.textContent = projects.length === 0 ? "No saved projects yet." : "";
  } catch {
    status.textContent = "Saved projects are unavailable in this browser.";
  }
}

function openProject(id) {
  if (id === null) return;
  try {
    const project = readProject(window.localStorage, id);
    if (project === null) {
      status.textContent = "This project could not be found in this browser.";
      return;
    }
    document.querySelector("#opened-project-name").textContent = project.name;
    const repository = document.querySelector("#opened-project-repository");
    if (project.repository) {
      repository.href = project.repository;
      repository.hidden = false;
    }
    document.querySelector("#project-home").hidden = true;
    document.querySelector("#project-view").hidden = false;
    document.title = `${project.name} · Agent SDLC`;
  } catch {
    status.textContent = "This saved project could not be opened.";
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(form));
  try {
    const project = createProject(window.localStorage, fields);
    window.location.assign(projectUrl(project.id));
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }
});

window.addEventListener("storage", showProjects);
showProjects();
openProject(new URLSearchParams(window.location.search).get("project"));
