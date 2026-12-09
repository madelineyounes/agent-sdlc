import { createProject, listProjects, readBrainstorm, readProject, saveBrainstorm } from "./projects.mjs";
import { openSpec } from "./spec.mjs";
import { openSketch } from "./sketch.mjs";

const form = document.querySelector("#new-project");
const error = document.querySelector("#project-error");
const status = document.querySelector("#project-list-status");
const list = document.querySelector("#project-list");
const projectId = new URLSearchParams(window.location.search).get("project");
const brainstorm = document.querySelector("#brainstorm");
const sourceList = document.querySelector("#brainstorm-sources");
const addSource = document.querySelector("#add-source");
const topicFilter = document.querySelector("#research-topic-filter");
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

function filterSources() {
  for (const group of sourceList.children) {
    const topic = group.querySelector('[name="source-topic"]').value.trim();
    group.hidden = topicFilter.value !== "" && topic !== topicFilter.value;
  }
}

function refreshTopics() {
  const current = topicFilter.value;
  const topics = [...new Set([...sourceList.children].map(
    group => group.querySelector('[name="source-topic"]').value.trim(),
  ).filter(Boolean))].sort((first, second) => first.localeCompare(second));
  topicFilter.replaceChildren(new Option("All topics", ""), ...topics.map(topic => new Option(topic, topic)));
  topicFilter.value = topics.includes(current) ? current : "";
  topicFilter.disabled = !topics.length;
  filterSources();
}

function appendSource({ title = "", url = "", topic = "", claim = "", origin = "builder" } = {}) {
  const fields = document.querySelector("#source-fields").content.firstElementChild.cloneNode(true);
  const titleInput = fields.querySelector('[name="source-title"]');
  titleInput.value = title;
  fields.querySelector('[name="source-url"]').value = url;
  fields.querySelector('[name="source-topic"]').value = topic;
  fields.querySelector('[name="source-claim"]').value = claim;
  fields.querySelector('[name="source-origin"]').value = origin;
  fields.querySelector("button").addEventListener("click", () => {
    fields.remove();
    refreshTopics();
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
    openSketch(project.id);
  } catch {
    status.textContent = "This saved project could not be opened.";
    return;
  }

  try {
    const { notes, sources } = readBrainstorm(window.localStorage, id);
    brainstorm.elements.notes.value = notes;
    sources.forEach(appendSource);
    refreshTopics();
  } catch {
    brainstormError.textContent = "Saved brainstorm data could not be opened.";
    for (const control of brainstorm.elements) control.disabled = true;
  }
}

addSource.addEventListener("click", () => {
  brainstormStatus.textContent = "";
  appendSource({ topic: topicFilter.value }).focus();
});
topicFilter.addEventListener("change", filterSources);
sourceList.addEventListener("change", event => {
  if (event.target.name === "source-topic") refreshTopics();
});
brainstorm.addEventListener("input", () => {
  brainstormStatus.textContent = "";
});
brainstorm.addEventListener("submit", (event) => {
  event.preventDefault();
  brainstormError.textContent = "";
  const fields = new FormData(brainstorm);
  const sources = [...sourceList.children].map(group => Object.fromEntries(
    ["title", "url", "topic", "claim", "origin"].map(name => [
      name, group.querySelector(`[name="source-${name}"]`).value,
    ]),
  ));
  try {
    saveBrainstorm(window.localStorage, projectId, { notes: fields.get("notes"), sources });
    brainstormStatus.textContent = "Brainstorm saved.";
  } catch (failure) {
    topicFilter.value = "";
    filterSources();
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
