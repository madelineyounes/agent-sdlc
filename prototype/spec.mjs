import { readBrainstorm } from "./projects.mjs";

const endpoint = "/api/spec";

async function requestSpec(url, options) {
  const response = await fetch(url, options);
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("Start the local coordinator to edit specs.");
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body;
}

function showSources(list, sources) {
  list.replaceChildren(...sources.map(({ title, url }) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.textContent = title;
    link.href = url;
    item.append(link);
    return item;
  }));
}

export async function openSpec(project) {
  const draft = document.querySelector("#spec-draft");
  const approval = document.querySelector("#spec-approval");
  const approved = document.querySelector("#spec-approved");
  const sources = document.querySelector("#spec-sources");
  const status = document.querySelector("#spec-status");
  const error = document.querySelector("#spec-error");
  let latest = null;

  function render(state) {
    latest = state.latest;
    draft.elements.journey.value = latest?.journey ?? "";
    draft.elements.criteria.value = latest?.criteria ?? "";
    sources.hidden = !latest?.sources.length;
    showSources(sources.querySelector("ul"), latest?.sources ?? []);
    approval.hidden = !latest?.journey || !latest?.criteria || latest.rationale !== null;
    approval.elements.rationale.value = "";
    status.textContent = latest
      ? `Revision ${latest.number} · ${latest.rationale === null ? "Draft" : "Approved"}`
      : "No saved spec yet.";
    approved.hidden = !state.approved;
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
      render(await requestSpec(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, revision: latest?.number ?? null }),
      }));
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
  }

  try {
    render(await requestSpec(`${endpoint}?${new URLSearchParams({ project: project.id })}`));
    draft.hidden = false;
  } catch (failure) {
    error.textContent = failure.message;
    return;
  }

  draft.addEventListener("input", () => { approval.hidden = true; });
  draft.addEventListener("submit", async event => {
    event.preventDefault();
    try {
      const { sources } = readBrainstorm(window.localStorage, project.id);
      await save({
        action: "save",
        project,
        journey: draft.elements.journey.value,
        criteria: draft.elements.criteria.value,
        sources,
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
