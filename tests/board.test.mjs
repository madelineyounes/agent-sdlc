import assert from "node:assert/strict";
import { test } from "node:test";
import { approveDesign, approveProposal, createBoard } from "../prototype/board.mjs";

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
