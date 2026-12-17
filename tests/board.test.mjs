import assert from "node:assert/strict";
import { test } from "node:test";
import { approveDesign, approveProposal, createBoard } from "../prototype/board.mjs";
import { formatChecks, parseChecks, waitingOn } from "../prototype/task-board.mjs";

test("approving the design releases its waiting issue and worker", () => {
  const board = createBoard();
  approveDesign(board);
  assert.equal(board.design.approvedRevision, board.design.revision);
  assert.equal(board.issues.find(({ number }) => number === 5).status, "Ready");
  assert.equal(board.agents.find(({ issue }) => issue === 5).status, "Ready");
  assert.equal(board.issues.find(({ number }) => number === 6).status, "In progress");
});

test("approving a proposal records the edited text without creating a GitHub issue", () => {
  const board = createBoard();
  approveProposal(board, " Refine runner failure messages ", " Explain the next action. ");
  assert.deepEqual(board.proposal, {
    title: "Refine runner failure messages",
    body: "Explain the next action.",
    approved: true,
  });
  assert.equal(board.issues.length, createBoard().issues.length);
});

test("an incomplete proposal cannot be approved", () => {
  const board = createBoard();
  assert.throws(() => approveProposal(board, " ", "Some description"), /title/i);
  assert.equal(board.proposal.approved, false);
});

test("required checks keep commands that contain colons", () => {
  const text = "Unit tests: python -m unittest\nDocs: curl http://localhost: 80\nDesign review";
  const checks = parseChecks(`\n ${text}\n`);
  assert.deepEqual(checks[1], { name: "Docs", command: "curl http://localhost: 80" });
  assert.deepEqual(checks[2], { name: "Design review", command: "" });
  assert.equal(formatChecks(checks), text);
});

test("a question lists every unfinished task that waits on it", () => {
  const task = (id, prerequisites, done = false) => ({ id, prerequisites, done });
  const tasks = [task("c", ["b"]), task("a", []), task("b", ["a"]), task("d", []), task("e", ["a"], true)];
  assert.deepEqual(waitingOn(tasks, "a").map(({ id }) => id), ["c", "b"]);
});
