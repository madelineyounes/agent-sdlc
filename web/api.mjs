export async function coordinatorRequest(url, body) {
  const response = await fetch(url, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("Start the local coordinator to use the project workspace.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

// Only versioned drafts are safe to replay. Approvals and launches require a fresh click.
export async function saveDraft(url, body) {
  const project = body.project.id ?? body.project;
  const kind = body.task ? "issue:" + body.task : body.action;
  const key = `arachne:pending:${project}:${kind}`;
  try {
    const result = await coordinatorRequest(url, body);
    try { localStorage.removeItem(key); } catch { /* Browser storage is optional. */ }
    return result;
  } catch (error) {
    if (!(error instanceof TypeError)) throw error;
    try {
      localStorage.setItem(key, JSON.stringify({ body }));
    } catch {
      throw new Error("Browser storage is unavailable. Keep this page open and retry when connected.");
    }
    throw new Error("Draft kept in this browser. It will save when the coordinator answers.");
  }
}

export async function flushDrafts(project) {
  const updates = {};
  let storage;
  try { storage = window.localStorage; } catch { return updates; }
  const prefix = `arachne:pending:${project}:`;
  for (const key of Object.keys(storage).filter(name => name.startsWith(prefix))) {
    const pending = storage.getItem(key);
    if (!pending) continue;
    const { body } = JSON.parse(pending);
    const { action, task } = body;
    if ((body.project.id ?? body.project) !== project) continue;
    if (!["save", "sketch", "brainstorm"].includes(action)) continue;
    if (task && action !== "save") continue;
    const target = task ? "/api/task-issue-publication" : action === "save" ? "/api/spec" : "/api/projects";
    const result = await coordinatorRequest(target, body);
    if (localStorage.getItem(key) === pending) localStorage.removeItem(key);
    if (action !== "save") updates[action] = { version: result.version, content: body.content };
  }
  return updates;
}
