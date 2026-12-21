import { checkBrainstorm, loadProject, saveProject } from "./projects.mjs";
import { fillLibraryChoices } from "./library-choices.mjs";
import { openSpec } from "./spec.mjs";
import { openSketch } from "./sketch.mjs";
import { coordinatorRequest } from "../web/api.mjs";
import { sidebar } from "../web/shell.mjs";

const error = document.querySelector("#project-error");
const projectId = new URLSearchParams(window.location.search).get("project");
const brainstorm = document.querySelector("#brainstorm");
const sourceList = document.querySelector("#brainstorm-sources");
const addSource = document.querySelector("#add-source");
const topicFilter = document.querySelector("#research-topic-filter");
const brainstormError = document.querySelector("#brainstorm-error");
const brainstormStatus = document.querySelector("#brainstorm-status");
let brainstormVersion = 0;

let counts = {};

async function countWaiting(project) {
  const { projects } = await coordinatorRequest("/api/overview");
  const found = projects.find(({ id }) => id === project.id);
  counts = { running: found.running, needs: found.needs.length, ready: found.needs.filter(({ kind }) => kind === "merge").length };
  showSidebar(project);
}

function showSidebar(project) {
  const section = { "#spec-title": "specs", "#learn": "learn" }[window.location.hash] ?? "brainstorm";
  document.querySelector("#sidebar").replaceChildren(sidebar(project, section, counts));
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
  try {
    const { project, brainstorm: saved, sketch } = await loadProject(id);
    document.querySelector("#opened-project-name").textContent = project.name;
    const repository = document.querySelector("#opened-project-repository");
    if (project.repository) {
      repository.href = project.repository;
      repository.hidden = false;
    }
    showSidebar(project);
    // The counts are extra, so the page still works without them.
    countWaiting(project).catch(() => {});
    window.addEventListener("hashchange", () => showSidebar(project));
    document.querySelector("#project-view").hidden = false;
    document.title = `${project.name} · Arachne`;
    // The page fills in after it loads, so go to the linked section once it is there.
    openSpec(project).then(() => {
      if (window.location.hash) document.querySelector(window.location.hash)?.scrollIntoView();
    });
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
    error.textContent = failure.message;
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

openProject(projectId ?? "");
