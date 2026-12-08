import assert from "node:assert/strict";
import { test } from "node:test";

import { createProject, readProject, listProjects } from "../prototype/projects.mjs";

class MemoryStorage {
  values = new Map();

  get length() { return this.values.size; }
  key(index) { return [...this.values.keys()][index] ?? null; }
  getItem(key) { return this.values.get(key) ?? null; }
  setItem(key, value) { this.values.set(key, value); }
}

test("saved projects reopen independently, even when names match", () => {
  const storage = new MemoryStorage();
  storage.setItem("another-app", "ignore this");
  const first = createProject(storage, { name: " Notes ", repository: "https://example.com/team/notes" },
    () => "first");
  const second = createProject(storage, { name: "Notes" }, () => "second");

  assert.deepEqual(readProject(storage, "first"), first);
  assert.deepEqual(listProjects(storage), [
    { id: "first", name: "Notes", repository: "https://example.com/team/notes" },
    { id: "second", name: "Notes", repository: "" },
  ]);
  assert.equal(second.id, "second");
  assert.equal(readProject(storage, "unknown"), null);
});

test("invalid names and unsafe repository links leave saved projects unchanged", () => {
  const storage = new MemoryStorage();
  assert.throws(() => createProject(storage, { name: "   " }), /project name/i);
  for (const repository of ["javascript:alert(1)", "not a URL", "https://user:secret@example.com"]) {
    assert.throws(() => createProject(storage, { name: "Project", repository }), /repository URL/i);
  }
  assert.deepEqual(listProjects(storage), []);
});

test("write failures are reported without creating a project", () => {
  const storage = new MemoryStorage();
  storage.setItem = () => { throw new Error("storage unavailable"); };
  assert.throws(() => createProject(storage, { name: "Draft" }, () => "draft"), /storage unavailable/);
  assert.deepEqual(listProjects(storage), []);
});
