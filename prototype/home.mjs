import {
  checkBrainstorm, importBrowserProjects, listProjects, loadProject, newProject, removeImportedProjects, saveProject,
} from "./projects.mjs";
import { fillLibraryChoices } from "./library-choices.mjs";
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
const imported = document.querySelector("#browser-projects");
let brainstormVersion = 0;
let shownProjects;

function projectUrl(id) {
  return `?${new URLSearchParams({ project: id })}`;
}

async function showProjects() {
  try {
    const projects = await listProjects();
    // Replacing unchanged links could swallow the click that focused the window.
    if (JSON.stringify(projects) === shownProjects) return;
    shownProjects = JSON.stringify(projects);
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
  } catch (failure) {
    status.textContent = failure.message;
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
    results = await importBrowserProjects(window.localStorage);
  } catch {
    // A browser that blocks storage has no older projects to copy.
  }
  imported.hidden = !results.length;
  imported.querySelector("ul").replaceChildren(...results.map(result => {
    const item = document.createElement("li");
    item.textContent = importText(result);
    return item;
  }));
  imported.querySelector("button").hidden = results.every(({ error }) => error);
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

function appendSource({ title = "", url = "", topic = "", claim = "", origin = "builder", library = "" } = {}) {
  const fields = document.querySelector("#source-fields").content.firstElementChild.cloneNode(true);
  const titleInput = fields.querySelector('[name="source-title"]');
  titleInput.value = title;
  fields.querySelector('[name="source-url"]').value = url;
  fields.querySelector('[name="source-topic"]').value = topic;
  fields.querySelector('[name="source-claim"]').value = claim;
  fields.querySelector('[name="source-origin"]').value = origin;
  fields.querySelector('[name="source-library"]').value = library;
  if (library) fields.querySelector("legend").textContent = "Source from your Library";
  fields.querySelector("button").addEventListener("click", () => {
    fields.remove();
    refreshTopics();
    brainstormStatus.textContent = "";
    addSource.focus();
  });
  sourceList.append(fields);
  return titleInput;
}

async function openProject(id) {
  if (id === null) return;
  try {
    const { project, brainstorm: saved, sketch } = await loadProject(id);
    document.querySelector("#opened-project-name").textContent = project.name;
    const repository = document.querySelector("#opened-project-repository");
    if (project.repository) {
      repository.href = project.repository;
      repository.hidden = false;
    }
    document.querySelector("#project-home").hidden = true;
    document.querySelector("#project-view").hidden = false;
    document.title = `${project.name} · Arachne`;
    openSpec(project);
    openSketch(project.id, sketch);
    brainstormVersion = saved?.version ?? 0;
    brainstorm.elements.notes.value = saved?.content.notes ?? "";
    for (const source of saved?.content.sources ?? []) appendSource(source);
    refreshTopics();
    fillLibraryChoices(document.querySelector("#insert-library"), () => true, item => {
      brainstormStatus.textContent = "";
      // A claim is short, and the original keeps the full text.
      appendSource({ ...item, topic: topicFilter.value, claim: item.detail.slice(0, 240), origin: "builder", library: item.id }).focus();
    }).catch(failure => { brainstormError.textContent = failure.message; });
  } catch (failure) {
    status.textContent = failure.message;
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
brainstorm.addEventListener("submit", async (event) => {
  event.preventDefault();
  brainstormError.textContent = "";
  const fields = new FormData(brainstorm);
  const sources = [...sourceList.children].map(group => Object.fromEntries(
    ["title", "url", "topic", "claim", "origin", "library"].map(name => [
      name, group.querySelector(`[name="source-${name}"]`).value,
    ]),
  ));
  brainstorm.inert = true;
  try {
    const content = checkBrainstorm({ notes: fields.get("notes"), sources });
    ({ version: brainstormVersion } = await saveProject(
      { action: "brainstorm", project: projectId, version: brainstormVersion, content }));
    brainstormStatus.textContent = "Brainstorm saved.";
  } catch (failure) {
    topicFilter.value = "";
    filterSources();
    brainstormStatus.textContent = "";
    brainstormError.textContent = failure.message;
  } finally {
    brainstorm.inert = false;
    event.submitter?.focus();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(form));
  try {
    const { project } = await saveProject({ action: "create", project: newProject(fields) });
    window.location.assign(projectUrl(project.id));
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }
});

imported.querySelector("button").addEventListener("click", () => {
  removeImportedProjects(window.localStorage);
  importProjects();
});
window.addEventListener("focus", showProjects);
await importProjects();
await showProjects();
openProject(projectId);
