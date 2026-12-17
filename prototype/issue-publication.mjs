import { coordinatorRequest } from "./coordinator-api.mjs";

export function setupIssuePublication(section, project, updateBoard) {
  const form = document.querySelector("#issue-publication");
  const save = document.querySelector("#save-issue-publication");
  const approve = document.querySelector("#approve-issue-publication");
  const publish = document.querySelector("#publish-issue-publication");
  const status = document.querySelector("#issue-publication-status");
  const error = document.querySelector("#issue-publication-error");
  const fields = ["repository", "title", "body"];
  let task;
  let revision;

  function updateActions() {
    const draft = task?.issue_draft;
    const state = draft?.state;
    const locked = state === "pending" || state === "published";
    const clean = draft && fields.every(name => draft[name] === form.elements[name].value.trim());
    for (const name of fields) form.elements[name].readOnly = locked;
    save.hidden = locked;
    approve.hidden = state !== "draft" || !clean;
    publish.hidden = !(state === "pending" || (state === "approved" && clean));
    publish.textContent = state === "pending" ? "Check GitHub" : "Publish on GitHub";
  }

  function show(selected, approvedRevision) {
    task = selected;
    revision = approvedRevision;
    const draft = task?.issue_draft;
    form.hidden = !task;
    form.elements.repository.value = draft?.repository ?? "";
    form.elements.title.value = draft?.title ?? task?.title ?? "";
    form.elements.body.value = draft?.body ?? "";
    error.textContent = "";
    status.textContent = {
      draft: "Draft saved.",
      approved: "Approved for publication.",
      pending: "GitHub has not confirmed the result. Check GitHub before continuing.",
      published: "Issue published and linked to this task.",
    }[draft?.state] ?? "";
    updateActions();
  }

  async function act(action) {
    const activeTask = task;
    const activeRevision = revision;
    const values = Object.fromEntries(new FormData(form));
    error.textContent = "";
    section.inert = true;
    try {
      const data = await coordinatorRequest("/api/task-issue-publication", {
        ...values, project, revision, task: task.id, id: task.issue_draft?.id, action,
      });
      if (task !== activeTask || revision !== activeRevision) return;
      updateBoard(data);
      show(data.tasks.find(candidate => candidate.id === task.id), revision);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      section.inert = false;
    }
  }

  form.addEventListener("input", updateActions);
  form.addEventListener("submit", event => {
    event.preventDefault();
    act("save");
  });
  approve.addEventListener("click", () => act("approve"));
  publish.addEventListener("click", () => act("publish"));
  return show;
}
