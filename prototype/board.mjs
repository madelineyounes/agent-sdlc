export const columns = ["Backlog", "Ready", "In progress", "Waiting", "Review", "Done"];

export function createBoard() {
  return {
    issues: [
      { number: 7, title: "Isolate worktrees and enforce the agent limit", status: "Backlog" },
      { number: 11, title: "Sync GitHub issues and approved proposals", status: "Ready" },
      { number: 6, title: "Define the coding-runner contract", status: "In progress", agent: "Runner engineer" },
      { number: 5, title: "Persist workstream state in Neo4j", status: "Waiting", agent: "Graph designer" },
      { number: 4, title: "Prototype the decision inbox and issue board", status: "Review", agent: "Board reviewer" },
    ],
    agents: [
      { issue: 6, name: "Runner engineer", runner: "Codex", model: "gpt-5.4", status: "Working", activity: "Drafting the shared session event contract." },
      { issue: 5, name: "Graph designer", runner: "Cline", model: "qwen3", status: "Waiting on you", activity: "Waiting for a decision on where to keep session transcripts." },
      { issue: 4, name: "Board reviewer", runner: "Claude Code", model: "sonnet", status: "Ready for review", activity: "The board and decision flow are ready to try." },
    ],
    design: { revision: 1, approvedRevision: null },
    proposal: {
      title: "Document runner capability errors",
      body: "Show the installed runner version and the next action when a configured session control is unavailable.",
      approved: false,
    },
  };
}

export function approveDesign(board) {
  if (board.design.approvedRevision === board.design.revision) return;
  board.design.approvedRevision = board.design.revision;
  board.issues.find(({ number }) => number === 5).status = "Ready";
  Object.assign(board.agents.find(({ issue }) => issue === 5), {
    status: "Ready",
    activity: "You approved the transcript design. This task can start.",
  });
}

export function approveProposal(board, title, body) {
  if (board.proposal.approved) return;
  title = title.trim();
  body = body.trim();
  if (!title || !body) {
    throw new Error("Enter a title and description before approving.");
  }
  board.proposal = { title, body, approved: true };
}
