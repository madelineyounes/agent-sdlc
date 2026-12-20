import { loadProject } from "./projects.mjs";
import { coordinatorRequest } from "../web/api.mjs";
import { showSources } from "./sources.mjs";
import { setupLearn } from "./learn.mjs";

const endpoint = "/api/spec";

export async function openSpec(project) {
  const draft = document.querySelector("#spec-draft");
  const approval = document.querySelector("#spec-approval");
  const carries = document.querySelector("#spec-carries");
  const approved = document.querySelector("#spec-approved");
  const sources = document.querySelector("#spec-sources");
  const status = document.querySelector("#spec-status");
  const error = document.querySelector("#spec-error");
  const learnError = document.querySelector("#learn-error");
  const showLearn = setupLearn(body => learn({ project: project.id, revision: learned, ...body }));
  let learned;
  let latest = null;

  async function learn(body) {
    const query = new URLSearchParams({ project: project.id, revision: learned });
    learnError.textContent = "";
    try {
      showLearn(await coordinatorRequest(body ? "/api/tasks" : `/api/tasks?${query}`, body));
    } catch (failure) {
      learnError.textContent = failure.message;
    }
  }

  function render(state) {
    latest = state.latest;
    draft.elements.journey.value = latest?.journey ?? "";
    draft.elements.criteria.value = latest?.criteria ?? "";
    sources.hidden = !latest?.sources.length;
    showSources(sources.querySelector("ul"), latest?.sources ?? []);
    approval.hidden = !latest?.journey || !latest?.criteria || latest.rationale !== null;
    approval.elements.rationale.value = "";
    carries.hidden = !state.carries.length;
    carries.querySelector("ul").replaceChildren(...state.carries.map(([title, changed]) => {
      const item = document.createElement("li");
      item.textContent = changed ? `${title} (needs your review because its criteria changed)` : title;
      return item;
    }));
    status.textContent = latest
      ? `Revision ${latest.number} · ${latest.rationale === null ? "Draft" : "Approved"}`
      : "No saved spec yet.";
    approved.hidden = !state.approved;
    learned = state.approved?.number;
    if (learned) learn();
    if (state.approved) {
      approved.querySelector("summary").textContent = `Approved revision ${state.approved.number}`;
      approved.querySelector("[data-journey]").textContent = state.approved.journey;
      approved.querySelector("[data-criteria]").textContent = state.approved.criteria;
      approved.querySelector("[data-rationale]").textContent = state.approved.rationale;
      showSources(approved.querySelector("ul"), state.approved.sources);
    }
  }

  async function save(body) {
    error.textContent = "";
    const controls = [...draft.elements, ...approval.elements];
    controls.forEach(control => { control.disabled = true; });
    try {
      render(await coordinatorRequest(endpoint, { ...body, revision: latest?.number ?? null }));
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
  }

  try {
    render(await coordinatorRequest(`${endpoint}?${new URLSearchParams({ project: project.id })}`));
    draft.hidden = false;
  } catch (failure) {
    error.textContent = failure.message;
    return;
  }

  draft.addEventListener("input", () => { approval.hidden = true; });
  draft.addEventListener("submit", async event => {
    event.preventDefault();
    try {
      const { brainstorm } = await loadProject(project.id);
      await save({
        action: "save",
        project,
        journey: draft.elements.journey.value,
        criteria: draft.elements.criteria.value,
        sources: brainstorm?.content.sources ?? [],
      });
    } catch (failure) {
      error.textContent = failure.message;
    }
  });
  approval.addEventListener("submit", async event => {
    event.preventDefault();
    await save({ action: "approve", project: project.id, rationale: approval.elements.rationale.value });
  });
}
