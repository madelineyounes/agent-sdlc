import { createProject, listProjects, readBrainstorm, readProject, saveBrainstorm } from "./projects.mjs";
import { openSpec } from "./spec.mjs";

const form = document.querySelector("#new-project");
const error = document.querySelector("#project-error");
const status = document.querySelector("#project-list-status");
const list = document.querySelector("#project-list");
const projectId = new URLSearchParams(window.location.search).get("project");
const brainstorm = document.querySelector("#brainstorm");
const sourceList = document.querySelector("#brainstorm-sources");
const addSource = document.querySelector("#add-source");
const brainstormError = document.querySelector("#brainstorm-error");
const brainstormStatus = document.querySelector("#brainstorm-status");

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

function appendSource({ title = "", url = "" } = {}) {
  const fields = document.querySelector("#source-fields").content.firstElementChild.cloneNode(true);
  const titleInput = fields.querySelector('[name="source-title"]');
  titleInput.value = title;
  fields.querySelector('[name="source-url"]').value = url;
  fields.querySelector("button").addEventListener("click", () => {
    fields.remove();
    brainstormStatus.textContent = "";
    addSource.focus();
  });
  sourceList.append(fields);
  return titleInput;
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
    openSpec(project);
  } catch {
    status.textContent = "This saved project could not be opened.";
    return;
  }

  try {
    const { notes, sources } = readBrainstorm(window.localStorage, id);
    brainstorm.elements.notes.value = notes;
    sources.forEach(appendSource);
  } catch {
    brainstormError.textContent = "Saved brainstorm data could not be opened.";
    for (const control of brainstorm.elements) control.disabled = true;
  }
}

addSource.addEventListener("click", () => {
  brainstormStatus.textContent = "";
  appendSource().focus();
});
brainstorm.addEventListener("input", () => {
  brainstormStatus.textContent = "";
});
brainstorm.addEventListener("submit", (event) => {
  event.preventDefault();
  brainstormError.textContent = "";
  const fields = new FormData(brainstorm);
  const urls = fields.getAll("source-url");
  const sources = fields.getAll("source-title").map((title, index) => ({ title, url: urls[index] }));
  try {
    saveBrainstorm(window.localStorage, projectId, { notes: fields.get("notes"), sources });
    brainstormStatus.textContent = "Brainstorm saved.";
  } catch (failure) {
    brainstormStatus.textContent = "";
    brainstormError.textContent = failure.message;
  }
});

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
openProject(projectId);
