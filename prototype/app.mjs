import { approveDesign, approveProposal, columns, createBoard } from "./board.mjs";
import { coordinatorRequest } from "./coordinator-api.mjs";

const repository = "https://github.com/madelineyounes/agent-sdlc";
const capabilities = document.querySelector("#runner-capabilities");
const capabilityStatus = document.querySelector("#runner-capability-status");
const capabilityList = document.querySelector("#runner-capability-list");

capabilities.addEventListener("toggle", async () => {
  if (!capabilities.open || capabilityList.children.length) return;
  capabilityStatus.textContent = "Checking runner capabilities…";
  try {
    const { runners } = await coordinatorRequest("/api/runners");
    capabilityList.replaceChildren(...runners.map(runner => {
      const item = document.createElement("li");
      const name = [runner.name, runner.version].filter(Boolean).join(" ");
      const controls = [
        runner.resume ? "Resume verified" : "Resume unavailable",
        runner.stop ? "Stop verified" : "Stop unavailable",
      ];
      item.textContent = [name, runner.available ? "Detected" : "Unavailable", ...controls, runner.detail].filter(Boolean).join(" · ");
      return item;
    }));
    capabilityStatus.textContent = "";
  } catch (error) {
    capabilityStatus.textContent = error.message;
  }
});
const boardElement = document.querySelector("#board");
const details = document.querySelector("#details");
const heading = document.querySelector("#details-title");
const agents = document.querySelector("#agents");
const announcement = document.querySelector("#announcement");
let board = createBoard();
let selectedIssue = null;

function render() {
  boardElement.innerHTML = columns.map((status, index) => {
    const issues = board.issues.filter((issue) => issue.status === status);
    return `<section class="column" data-status="${status}" aria-labelledby="column-${index}">
      <div class="column-heading"><h3 id="column-${index}">${status}</h3><span>${issues.length}</span></div>
      ${issues.map((issue) => `<article class="issue-card">
        <a class="issue-number" href="${repository}/issues/${issue.number}" aria-label="Open issue ${issue.number} on GitHub">#${issue.number} ↗</a>
        <button class="text-button" type="button" data-issue="${issue.number}">${issue.title}</button>
        ${issue.agent ? `<small>${issue.agent}</small>` : ""}
      </article>`).join("")}
    </section>`;
  }).join("");

  const active = board.agents.filter((agent) => agent.status === "Working").length;
  document.querySelector("#session-count").textContent = `${active} / 8 active`;
  agents.innerHTML = board.agents.map((agent) => `<article class="agent-card">
    <button class="agent-name text-button" type="button" data-issue="${agent.issue}">${agent.name}</button>
    <div class="agent-meta"><span>${agent.runner} · ${agent.model}</span><span class="pill">${agent.status}</span></div>
    <p>${agent.activity}</p>
  </article>`).join("");

  const needsDesignApproval = board.design.approvedRevision !== board.design.revision;
  document.querySelector("#decision-count").textContent =
    `${Number(needsDesignApproval) + Number(!board.proposal.approved)} pending`;
  if (selectedIssue) {
    renderSession();
  } else {
    renderDecisions();
  }
}

function renderDecisions() {
  heading.textContent = "Needs you";
  details.innerHTML = `<article class="decision-card">
    <p class="section-label">Design revision ${board.design.revision} · <a href="${repository}/issues/5">#5</a></p>
    <h3>Where should full session transcripts live?</h3>
    <p><strong>Recommendation</strong> Store transcripts as files and link them from Neo4j. The board can still open the evidence from a session.</p>
    <p><strong>Alternative</strong> Store transcript text in Neo4j. This keeps text queries in one database and increases the data it must store.</p>
    ${board.design.approvedRevision === board.design.revision
      ? '<p class="result">Approved. The graph task is ready.</p>'
      : '<p class="muted">Issue #5 and the Graph designer are waiting for your decision.</p><button class="primary" type="button" data-approve-design>Approve recommendation</button>'}
  </article>
  <article class="decision-card">
    <p class="section-label">Issue proposal</p>
    <h3>Review a follow-up issue</h3>
    ${board.proposal.approved
      ? '<p class="result">Approved in demo. No GitHub issue was created.</p><h4 data-proposal-title></h4><p data-proposal-body></p>'
      : `<form id="issue-proposal">
        <label for="proposal-title">Title</label>
        <input id="proposal-title" name="title" required maxlength="120">
        <label for="proposal-body">Description</label>
        <textarea id="proposal-body" name="body" rows="3" required></textarea>
        <button class="primary" type="submit">Approve in demo</button>
        <p class="form-error" role="alert" hidden></p>
      </form>`}
  </article>`;
  if (board.proposal.approved) {
    details.querySelector("[data-proposal-title]").textContent = board.proposal.title;
    details.querySelector("[data-proposal-body]").textContent = board.proposal.body;
  } else {
    details.querySelector("#proposal-title").value = board.proposal.title;
    details.querySelector("#proposal-body").value = board.proposal.body;
  }
}

function renderSession() {
  const issue = board.issues.find(({ number }) => number === selectedIssue);
  const agent = board.agents.find(({ issue }) => issue === selectedIssue);
  heading.textContent = "Issue details";
  details.innerHTML = `<article class="decision-card">
    <button type="button" class="text-button back" data-back>← Back to decisions</button>
    <p class="section-label"><a href="${repository}/issues/${issue.number}">GitHub issue #${issue.number} ↗</a></p>
    <h3>${issue.title}</h3>
    <p><span class="pill">${issue.status}</span></p>
    ${agent
      ? `<p><strong>${agent.name}</strong> · ${agent.runner} · ${agent.model} · ${agent.status}</p><p>${agent.activity}</p>`
      : "<p>Awaiting an agent session.</p>"}
  </article>`;
}

function focusDetails() {
  heading.setAttribute("tabindex", "-1");
  heading.focus();
}

document.addEventListener("click", (event) => {
  const card = event.target.closest("[data-issue]");
  if (card) {
    selectedIssue = Number(card.dataset.issue);
    renderSession();
    focusDetails();
  } else if (event.target.closest("[data-back]")) {
    selectedIssue = null;
    renderDecisions();
    focusDetails();
  } else if (event.target.closest("[data-approve-design]")) {
    approveDesign(board);
    render();
    announcement.textContent = "Design approved. Issue 5 is ready.";
    focusDetails();
  }
});

details.addEventListener("input", (event) => {
  if (event.target.name === "title" || event.target.name === "body") {
    board.proposal[event.target.name] = event.target.value;
    event.target.form.querySelector(".form-error").hidden = true;
  }
});

details.addEventListener("submit", (event) => {
  event.preventDefault();
  const draft = new FormData(event.target);
  try {
    approveProposal(board, draft.get("title"), draft.get("body"));
  } catch (error) {
    const message = event.target.querySelector(".form-error");
    message.textContent = error.message;
    message.hidden = false;
    return;
  }
  render();
  announcement.textContent = "Issue proposal approved in the demo.";
  focusDetails();
});

document.querySelector("#reset").addEventListener("click", () => {
  board = createBoard();
  selectedIssue = null;
  render();
  announcement.textContent = "Demo reset.";
});

render();
