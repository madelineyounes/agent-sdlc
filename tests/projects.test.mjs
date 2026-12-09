import assert from "node:assert/strict";
import { test } from "node:test";

import {
  createProject, listProjects, readBrainstorm, readProject, saveBrainstorm,
} from "../prototype/projects.mjs";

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

test("brainstorm edits and source removals persist for only the selected project", () => {
  const storage = new MemoryStorage();
  const first = createProject(storage, { name: "Notes" }, () => "first");
  const second = createProject(storage, { name: "Notes" }, () => "second");
  const brainstorm = { notes: "Initial idea", sources: [{ title: " Reference ", url: "https://example.com" }] };
  saveBrainstorm(storage, first.id, brainstorm);
  saveBrainstorm(storage, second.id, { notes: "Other idea", sources: [] });

  assert.deepEqual(readBrainstorm(storage, first.id), {
    notes: "Initial idea", sources: [{ title: "Reference", url: "https://example.com/" }],
  });
  saveBrainstorm(storage, first.id, { notes: "Revised idea", sources: [] });
  assert.deepEqual(readBrainstorm(storage, first.id), { notes: "Revised idea", sources: [] });
  assert.deepEqual(readBrainstorm(storage, second.id), { notes: "Other idea", sources: [] });
  assert.deepEqual(listProjects(storage), [first, second]);
});

test("a rejected source leaves the last saved brainstorm intact", () => {
  const storage = new MemoryStorage();
  const initial = { notes: "", sources: [] };
  assert.deepEqual(readBrainstorm(storage, "first"), initial);
  saveBrainstorm(storage, "first", initial);
  assert.throws(() => saveBrainstorm(storage, "first", {
    notes: "Draft", sources: [{ title: "Unsafe link", url: "javascript:alert(1)" }],
  }), /source URL/i);
  assert.throws(() => saveBrainstorm(storage, "first", {
    notes: "Draft", sources: [{ title: " ", url: "https://example.com" }],
  }), /source a title/i);
  assert.deepEqual(readBrainstorm(storage, "first"), initial);
});

test("research topics, claims, and origin persist per project", () => {
  const storage = new MemoryStorage();
  const source = {
    title: "Project navigation", url: "https://example.com/related",
    topic: " Navigation ", claim: " Reopening uses the project URL. ", origin: "ai",
  };
  saveBrainstorm(storage, "first", { notes: "Builder notes", sources: [source] });
  assert.deepEqual(readBrainstorm(storage, "first"), {
    notes: "Builder notes",
    sources: [{ ...source, topic: "Navigation", claim: "Reopening uses the project URL." }],
  });
  assert.deepEqual(readBrainstorm(storage, "second"), { notes: "", sources: [] });
});
