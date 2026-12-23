import assert from "node:assert/strict";
import { test } from "node:test";

import {
  checkBrainstorm, importBrowserProjects, newProject, removeImportedProjects,
} from "../web/projects.mjs";

class MemoryStorage {
  values = new Map();

  get length() { return this.values.size; }
  key(index) { return [...this.values.keys()][index] ?? null; }
  getItem(key) { return this.values.get(key) ?? null; }
  setItem(key, value) { this.values.set(key, value); }
  removeItem(key) { this.values.delete(key); }
}

function browserWith(id, { notes, sketch, repository = "" } = {}) {
  const storage = new MemoryStorage();
  storage.setItem("another-app", "ignore this");
  storage.setItem(`agent-sdlc:project:${id}`, JSON.stringify({ id, name: "Notes", repository }));
  if (notes) storage.setItem(`agent-sdlc:brainstorm:${id}`, JSON.stringify({ notes, sources: [] }));
  if (sketch) storage.setItem(`agent-sdlc:sketch:${id}`, JSON.stringify(sketch));
  return storage;
}

test("a new project needs a name and a safe repository link", () => {
  assert.deepEqual(newProject({ name: " Notes ", repository: "https://example.com/team/notes" }, () => "first"),
    { id: "first", name: "Notes", repository: "https://example.com/team/notes" });
  assert.throws(() => newProject({ name: "   " }), /project name/i);
  for (const repository of ["javascript:alert(1)", "not a URL", "https://user:secret@example.com"]) {
    assert.throws(() => newProject({ name: "Project", repository }), /repository URL/i);
  }
});

test("sources are trimmed and unsafe or untitled ones are refused", () => {
  const source = {
    title: " Navigation ", url: "https://example.com", topic: " Home ", claim: " Uses the URL. ", origin: "ai",
  };
  assert.deepEqual(checkBrainstorm({ notes: " Keep ", sources: [source] }), {
    notes: " Keep ",
    sources: [{ title: "Navigation", url: "https://example.com/", topic: "Home", claim: "Uses the URL.", origin: "ai", library: "" }],
  });
  const linked = { title: "Dates", url: "", library: "item" };
  assert.equal(checkBrainstorm({ notes: "", sources: [linked] }).sources[0].url, "");
  const refused = { "source URL": { url: "javascript:alert(1)", library: "item" }, "source a title": { title: " " }, origin: { origin: "x" } };
  for (const [message, change] of Object.entries(refused)) {
    assert.throws(() => checkBrainstorm({ notes: "", sources: [{ ...source, ...change }] }), new RegExp(message, "i"));
  }
});

test("browser projects are copied once and removed only when asked", async () => {
  const sketch = { nodes: [], edges: [], groups: [], undo: null };
  const storage = browserWith("first", { notes: "Idea", sketch });
  const sent = [];
  const save = async body => { sent.push(body); return { kept: ["sketch"] }; };
  const expected = [{ id: "first", name: "Notes", kept: ["sketch"] }];
  assert.deepEqual(await importBrowserProjects(storage, save), expected);
  assert.deepEqual(await importBrowserProjects(storage, save), expected);
  assert.deepEqual(sent, [{
    action: "import", project: { id: "first", name: "Notes", repository: "" },
    brainstorm: { notes: "Idea", sources: [] }, sketch,
  }]);
  assert.ok(storage.getItem("agent-sdlc:brainstorm:first"));
  removeImportedProjects(storage);
  assert.deepEqual([...storage.values.keys()], ["another-app"]);
});

test("a project that could not be copied stays in the browser", async () => {
  const storage = browserWith("first", { notes: "Idea" });
  const before = new Map(storage.values);
  const [result] = await importBrowserProjects(storage, async () => { throw new Error("Store unavailable."); });
  assert.equal(result.error, "Store unavailable.");
  removeImportedProjects(storage);
  assert.deepEqual(storage.values, before);
});
