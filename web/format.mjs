export const statuses = ["Ready", "In progress", "Waiting", "In review", "Done"];
export const active = ["queued", "running"];

export const checkKinds = { command: "Command", unit: "Unit tests", journey: "Scripted journey", build: "Build", repository: "Repository check", review: "Review" };

export function checkKind(check) {
  return checkKinds[check.kind] || (check.command ? "Command" : "Review");
}

export function parseChecks(text) {
  return text.split("\n").map(line => line.trim()).filter(Boolean).map(line => {
    const [name, ...command] = line.split(": ");
    return { name, command: command.join(": ") };
  });
}

export function formatChecks(checks) {
  return checks.map(({ name, command }) => command ? `${name}: ${command}` : name).join("\n");
}

export function parseTags(text) {
  const tags = new Map();
  for (const tag of text.split(",").map(value => value.trim()).filter(Boolean)) {
    if (!tags.has(tag.toLowerCase())) tags.set(tag.toLowerCase(), tag);
  }
  return [...tags.values()];
}

export function waitingOn(tasks, id) {
  const found = new Set([id]);
  for (const key of found) {
    for (const task of tasks) if (task.prerequisites.includes(key)) found.add(task.id);
  }
  return tasks.filter(task => found.has(task.id) && task.id !== id && !task.done);
}

// Number a project's attempts in the order they started, newest first in the list.
export function numberedAttempts(tasks) {
  const all = tasks.flatMap(task => task.attempts.map((attempt, index) => ({ task, attempt, index })));
  all.sort((one, two) => one.attempt.created_at.localeCompare(two.attempt.created_at) || two.index - one.index);
  return all.map((row, index) => ({ ...row, number: index + 1 })).reverse();
}

export function shortCommit(commit) {
  return commit.slice(0, 7);
}

export function duration(from, to = new Date().toISOString()) {
  const minutes = Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 60000));
  if (minutes < 1) return "under a minute";
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function clock(time) {
  return new Date(time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function money(dollars) {
  if (dollars === null || dollars === undefined) return "Unknown";
  return `$${dollars.toFixed(dollars > 0 && dollars < 1 ? 4 : 2)}`;
}

export function checkSummary({ checks }) {
  checks = checks.filter(check => check.required !== false);
  const passed = checks.filter(({ status }) => status === "passed").length;
  const failed = checks.filter(({ status }) => status === "failed").length;
  if (failed) return `${failed} of ${checks.length} required checks failed`;
  return checks.length ? `${passed} of ${checks.length} required checks passed` : "No required check yet";
}

export function mergeable(review) {
  const required = review.checks.filter(check => check.required !== false);
  return required.length > 0 && required.every(({ status }) => status === "passed");
}

// Place each task one column after its last prerequisite.
export function graphColumns(tasks) {
  const known = new Map(tasks.map(task => [task.id, task]));
  const depths = new Map();
  const depth = task => {
    if (!depths.has(task.id)) {
      depths.set(task.id, 0);
      const before = task.prerequisites.filter(id => known.has(id)).map(id => depth(known.get(id)));
      depths.set(task.id, before.length ? Math.max(...before) + 1 : 0);
    }
    return depths.get(task.id);
  };
  const columns = [];
  for (const task of tasks) (columns[depth(task)] ??= []).push(task);
  return columns;
}

// How long a check ran. Older results and a person's review have no time.
export function checkTime({ seconds, status, command }) {
  if (!command || ["missing", "unapproved"].includes(status)) return "";
  if (seconds === null || seconds === undefined) return "Not recorded";
  if (seconds < 0.1) return "under 0.1 s";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
}

// A GitHub repository name from a project name, which the builder can still change.
export function repoSlug(name) {
  const slug = name.toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/-+/g, "-").replace(/^[-.]+|-+$/g, "");
  return slug.slice(0, 100) || "project";
}
