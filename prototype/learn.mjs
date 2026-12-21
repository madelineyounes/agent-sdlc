import { showSources } from "./sources.mjs";

// Describe why a task's commit looks the way it does, and whether anyone said so.
export function explainChoice(task, criteria) {
  const candidate = task.attempts.find(({ result }) => result?.outcome === "candidate")?.result.commit;
  const commit = task.approved_commit || candidate;
  if (!commit) return null;
  const decisions = task.attempts.map(({ decision }) => decision).filter(decision => decision?.answer);
  const confirmed = task.reasons.find(([made]) => made === commit)?.[1];
  const met = task.criteria.filter(key => key in criteria).map(key => `${key}: ${criteria[key]}`);
  return {
    commit, decisions, confirmed, met,
    inferred: confirmed || decisions.length ? null : task.goal || met.join("\n") || task.title,
  };
}

function line(tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

export function setupLearn(confirm) {
  const section = document.querySelector("#learn");
  const list = section.querySelector("#learn-choices");
  const shown = new Map();

  function choiceView(task, choice, spec) {
    const view = document.createElement("details");
    view.className = "issue-card";
    view.append(line("summary", task.title));
    if (choice.confirmed) view.append(line("h4", "Your reason"), line("p", choice.confirmed));
    for (const { question, answer, reason } of choice.decisions) {
      view.append(line("h4", `Decision: ${question.question}`), line("p", `You chose: ${answer}`), line("p", `Because: ${reason}`));
    }
    if (choice.inferred) {
      const form = document.createElement("form");
      const label = line("label", "Inferred reason. No decision explains this choice, so this comes from the task.");
      const reason = document.createElement("textarea");
      Object.assign(reason, { name: "reason", required: true, maxLength: 4000, rows: 3, value: choice.inferred });
      label.append(reason);
      const save = line("button", "Confirm as my reason");
      save.className = "secondary";
      form.append(label, save);
      form.addEventListener("submit", event => {
        event.preventDefault();
        confirm({ action: "confirm-reason", id: task.id, commit: choice.commit, reason: reason.value });
      });
      view.append(form);
    }
    view.append(line("h4", `Spec revision ${spec.number}`), line("p", `Approved because: ${spec.rationale}`));
    if (choice.met.length) {
      const met = document.createElement("ul");
      met.append(...choice.met.map(text => line("li", text)));
      view.append(met);
    }
    view.append(line("h4", task.approved_commit ? "Approved commit" : "Commit waiting for approval"), line("code", choice.commit));
    const pull = task.github_links.find(({ kind }) => kind === "pull");
    if (pull) {
      const link = line("a", "Open its pull request");
      link.href = pull.url;
      const row = document.createElement("p");
      row.append(link);
      view.append(row);
    }
    view.append(line("h4", "Sources for this revision"));
    if (spec.sources.length) {
      const sources = document.createElement("ul");
      showSources(sources, spec.sources);
      view.append(sources);
    } else {
      view.append(line("p", "The approved spec has no sources."));
    }
    return view;
  }

  // Rebuild only what changed, so a refresh does not clear a reason being edited.
  return ({ tasks, criteria, spec }) => {
    const views = [];
    for (const task of tasks) {
      const choice = explainChoice(task, criteria);
      if (!choice) continue;
      const key = JSON.stringify([task.title, task.approved_commit, task.github_links, choice, spec.number]);
      let current = shown.get(task.id);
      if (current?.key !== key) {
        const view = choiceView(task, choice, spec);
        view.open = current?.view.open ?? false;
        current = { key, view };
        shown.set(task.id, current);
      }
      views.push(current.view);
    }
    if (views.length !== list.children.length || views.some((view, index) => view !== list.children[index])) {
      list.replaceChildren(...views);
    }
    section.querySelector("#learn-empty").hidden = views.length > 0;
  };
}
