const prefix = "agent-sdlc:project:";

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
