import { sketchBoard } from "./board.mjs";
import { field, h } from "./dom.mjs";
import { checkBrainstorm, saveProject } from "./projects.mjs";

export function brainstormContent(context) {
  return context.brainstorm?.content ?? { notes: "", sources: [] };
}

// Notes and sources are saved together, so Brainstorm and Research share this.
export async function saveBrainstorm(context, change, finished = "") {
  const content = checkBrainstorm({ ...brainstormContent(context), ...change });
  const { version } = await saveProject({
    action: "brainstorm", project: context.project.id, version: context.brainstorm?.version ?? 0, content,
  });
  context.brainstorm = { version, content };
  context.say("Saved");
  context.paint(finished);
}

function notesCard(context, board) {
  const { notes } = brainstormContent(context);
  return h("details", { class: "card", "data-key": "plain-notes" }, h("summary", {}, "Plain notes"),
    h("form", { class: "form", "data-key": "notes", "aria-label": "Plain notes", onsubmit: async event => {
      event.preventDefault();
      const { value } = event.target.elements.notes;
      try {
        await saveBrainstorm(context, { notes: value }, "notes");
        const problem = event.submitter?.value === "board" ? board.addNotes(value) : "";
        if (problem) context.fail(new Error(problem));
      } catch (failure) {
        context.fail(failure);
      }
    } },
    field("Notes", h("textarea", { name: "notes", rows: 6 }, notes), "One idea per line. Add to the board makes a sticky note from each line."),
    h("div", { class: "row" }, h("button", { class: "primary" }, "Save notes"), h("button", { class: "button", value: "board" }, "Add to the board"))));
}

export function brainstormView(context) {
  const board = context.local.board ??= sketchBoard(context);
  board.refresh();
  return {
    title: "Brainstorm",
    mat: true,
    note: board.savedAt,
    actions: [board.spec],
    body: [board.root, notesCard(context, board)],
  };
}
