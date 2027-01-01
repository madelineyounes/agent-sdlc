import { coordinatorRequest, saveDraft } from "./api.mjs";
import { readSketch } from "./sketch-state.mjs";

const endpoint = "/api/projects";
const prefix = "agent-sdlc:project:";
const importedPrefix = "agent-sdlc:imported:";

function webAddress(value, message) {
  const url = URL.canParse(value.trim()) ? new URL(value.trim()) : null;
  if (!url || !["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new Error(message);
  }
  return url.href;
}

export function newProject({ name, repository = "" }, makeId = () => crypto.randomUUID()) {
  const title = name.trim();
  if (!title || title.length > 120) throw new Error("Enter a project name up to 120 characters.");
  return {
    id: makeId(), name: title,
    repository: repository.trim() && webAddress(repository, "Enter an HTTP or HTTPS repository URL without credentials."),
  };
}

export function checkBrainstorm({ notes, sources }) {
  if (typeof notes !== "string" || !Array.isArray(sources)) {
    throw new Error("Saved brainstorm data could not be read.");
  }
  return {
    notes,
    sources: sources.map(({ title, url, topic = "", claim = "", origin = "builder", library = "" }) => {
      const name = title.trim();
      if (!name || name.length > 120) {
        throw new Error("Give each source a title of up to 120 characters.");
      }
      const source = {
        title: name,
        url: library && !url.trim() ? "" : webAddress(url, "Enter an HTTP or HTTPS source URL without credentials."),
        topic: topic.trim(), claim: claim.trim(), origin, library,
      };
      if (source.topic.length > 80 || source.claim.length > 240 || !["builder", "ai"].includes(origin)) {
        throw new Error("Check the source topic, claim, and origin.");
      }
      return source;
    }),
  };
}

export async function listProjects() {
  return (await coordinatorRequest(endpoint)).projects;
}

export function loadProject(project) {
  return coordinatorRequest(`${endpoint}?${new URLSearchParams({ project })}`);
}

export function saveProject(body) {
  if (["brainstorm", "sketch"].includes(body.action)) return saveDraft(endpoint, body);
  return coordinatorRequest(endpoint, body);
}

function documentKeys(id) {
  return { brainstorm: `agent-sdlc:brainstorm:${id}`, sketch: `agent-sdlc:sketch:${id}` };
}

function browserIds(storage) {
  return Array.from({ length: storage.length }, (_, index) => storage.key(index))
    .filter(key => key?.startsWith(prefix)).map(key => key.slice(prefix.length));
}

// Older versions kept projects only in the browser. Each is copied once, and the
// original stays until the builder removes it.
export async function importBrowserProjects(storage, save = saveProject) {
  const results = [];
  for (const id of browserIds(storage)) {
    let name = id;
    try {
      const project = JSON.parse(storage.getItem(prefix + id));
      name = project.name;
      const marker = storage.getItem(importedPrefix + id);
      let kept = marker && JSON.parse(marker);
      if (!kept) {
        const keys = documentKeys(id);
        const notes = storage.getItem(keys.brainstorm);
        ({ kept } = await save({
          action: "import",
          project: { ...newProject(project), id },
          brainstorm: notes && checkBrainstorm(JSON.parse(notes)),
          sketch: storage.getItem(keys.sketch) && readSketch(storage, id),
        }));
        storage.setItem(importedPrefix + id, JSON.stringify(kept));
      }
      results.push({ id, name, kept });
    } catch (failure) {
      const unreadable = failure instanceof SyntaxError;
      results.push({ id, name, error: unreadable ? "Its saved data could not be read." : failure.message });
    }
  }
  return results;
}

export function removeImportedProjects(storage) {
  for (const id of browserIds(storage)) {
    if (storage.getItem(importedPrefix + id) === null) continue;
    for (const key of [...Object.values(documentKeys(id)), importedPrefix + id, prefix + id]) {
      storage.removeItem(key);
    }
  }
}
