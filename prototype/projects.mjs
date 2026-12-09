const prefix = "agent-sdlc:project:";
const brainstormPrefix = "agent-sdlc:brainstorm:";

function repositoryUrl(value) {
  const url = value.trim();
  if (!url) return "";
  if (!URL.canParse(url)) throw new Error("Enter an HTTP or HTTPS repository URL.");
  const parsed = new URL(url);
  if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) {
    throw new Error("Enter an HTTP or HTTPS repository URL without credentials.");
  }
  return parsed.href;
}

export function createProject(storage, { name, repository = "" }, makeId = () => crypto.randomUUID()) {
  const title = name.trim();
  if (!title || title.length > 120) throw new Error("Enter a project name up to 120 characters.");
  const project = { id: makeId(), name: title, repository: repositoryUrl(repository) };
  const key = prefix + project.id;
  if (storage.getItem(key) !== null) throw new Error("Could not create a unique project. Try again.");
  storage.setItem(key, JSON.stringify(project));
  return project;
}

export function readProject(storage, id) {
  const stored = storage.getItem(prefix + id);
  if (stored === null) return null;
  const project = JSON.parse(stored);
  if (project?.id !== id || typeof project.name !== "string" || typeof project.repository !== "string") {
    throw new Error("Saved project data could not be read.");
  }
  return { id, name: project.name, repository: repositoryUrl(project.repository) };
}

export function listProjects(storage) {
  const keys = Array.from({ length: storage.length }, (_, index) => storage.key(index));
  return keys.filter((key) => key?.startsWith(prefix))
    .map((key) => readProject(storage, key.slice(prefix.length)))
    .filter(Boolean)
    .sort((first, second) => first.name.localeCompare(second.name));
}

function validateBrainstorm({ notes, sources }) {
  if (typeof notes !== "string" || !Array.isArray(sources)) {
    throw new Error("Saved brainstorm data could not be read.");
  }
  return {
    notes,
    sources: sources.map(({ title, url, topic = "", claim = "", origin = "builder" }) => {
      const name = title.trim();
      if (!name || name.length > 120) {
        throw new Error("Give each source a title of up to 120 characters.");
      }
      const address = URL.canParse(url) ? new URL(url) : null;
      if (!address || !["http:", "https:"].includes(address.protocol) || address.username || address.password) {
        throw new Error("Enter an HTTP or HTTPS source URL without credentials.");
      }
      const group = topic.trim();
      const supportedClaim = claim.trim();
      if (group.length > 80 || supportedClaim.length > 240 || !["builder", "ai"].includes(origin)) {
        throw new Error("Check the source topic, claim, and origin.");
      }
      return {
        title: name, url: address.href,
        ...(group && { topic: group }),
        ...(supportedClaim && { claim: supportedClaim }),
        ...(origin === "ai" && { origin }),
      };
    }),
  };
}

export function readBrainstorm(storage, projectId) {
  const stored = storage.getItem(brainstormPrefix + projectId);
  return stored === null ? { notes: "", sources: [] } : validateBrainstorm(JSON.parse(stored));
}

export function saveBrainstorm(storage, projectId, brainstorm) {
  const saved = validateBrainstorm(brainstorm);
  storage.setItem(brainstormPrefix + projectId, JSON.stringify(saved));
}
