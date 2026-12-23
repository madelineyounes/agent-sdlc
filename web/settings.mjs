import { choice, field, h } from "./dom.mjs";
import { routesCards } from "./routes.mjs";

const mats = ["green", "black", "blue", "cream"];

export function saved(name, usual = "") {
  try { return localStorage.getItem(`arachne:${name}`) || usual; } catch { return usual; }
}

export function save(name, value) {
  try { localStorage.setItem(`arachne:${name}`, value); } catch { /* Used until the page closes. */ }
}

export function appearanceCard() {
  const form = h("form", { class: "card form", "aria-labelledby": "appearance-title" },
    h("h2", { id: "appearance-title" }, "Appearance"),
    h("p", { class: "muted" }, "Your mat and theme, for every project in this browser."),
    h("fieldset", {}, h("legend", {}, "Mat"), h("div", { class: "swatches" }, mats.map(mat => h("label", {},
      h("input", { class: "visually-hidden", type: "radio", name: "mat", value: mat, checked: saved("mat", "green") === mat }),
      h("i", { "data-mat": mat }), mat[0].toUpperCase() + mat.slice(1))))),
    choice("checkbox", "reduce", "on", "Reduce texture. Plain paper and flat ink, with no dots, grain, or off-register edges.", saved("reduce") === "on"),
    choice("checkbox", "text", "larger", "Larger text", saved("text") === "larger"),
    h("p", { class: "small muted" }, "Arachne also follows your system settings for reduced motion and higher contrast."));
  form.addEventListener("change", () => {
    const values = new FormData(form);
    for (const name of ["mat", "reduce", "text"]) save(name, values.get(name) ?? "off");
    dispatchEvent(new Event("arachne:appearance"));
  });
  return form;
}

function runCard({ board, act }) {
  return h("form", {
    class: "card form", "data-key": "checkout", "aria-labelledby": "checkout-title",
    onsubmit: event => {
      event.preventDefault();
      act("/api/attempts", { action: "checkout", path: event.target.elements.path.value }, "checkout");
    },
  },
  h("h2", { id: "checkout-title" }, "Local checkout"),
  field("Folder", h("input", { name: "path", value: board.checkout, required: true, maxlength: 1000 }),
    "Full path of the Git checkout on this computer. Each attempt starts from its latest commit in a separate worktree, so uncommitted changes are not included."),
  h("button", { class: "primary" }, "Save checkout"));
}

function limitsCard({ board, act }) {
  const number = (label, name, min, max, step, hint) => field(label,
    h("input", { type: "number", name, min, max, step, value: board.limits[name], required: true }), hint);
  return h("form", {
    class: "card form", "data-key": "limits", "aria-labelledby": "limits-title",
    onsubmit: event => {
      event.preventDefault();
      const values = [...new FormData(event.target)].map(([name, value]) => [name, Number(value)]);
      act("/api/attempts", { action: "limits", ...Object.fromEntries(values) }, "limits");
    },
  },
  h("h2", { id: "limits-title" }, "Limits for each attempt"),
  number("Total minutes", "minutes", 1, 1440, "any"),
  number("Minutes without output", "quiet_minutes", 1, 1440, "any"),
  number("Spend limit in US dollars", "dollars", 0, 1000, "any", "Use 0 for no limit. The runner checks between steps, so it can go slightly over."),
  number("Automatic retries after a failure", "retries", 0, 5, 1, "Each retry gets the full limits again."),
  h("button", { class: "primary" }, "Save limits"));
}

function runnersCard({ runners }) {
  return h("section", { class: "card", "aria-labelledby": "runners-title" },
    h("h2", { id: "runners-title" }, "Runners on this computer"),
    h("ul", { class: "plain stack" }, runners.map(runner => h("li", {},
      h("strong", {}, runner.name, " ", runner.version), " ",
      h("span", { class: `pill ${runner.available ? "pass" : ""}` }, runner.available ? "Detected" : "Not installed"),
      h("p", { class: "small muted" }, [
        runner.resume ? "Can resume a session" : "Cannot resume a session",
        runner.spend_limit ? "supports a spend limit" : "no spend limit",
      ].join(", "), ". ", runner.detail)))));
}

export function settingsView(context) {
  return {
    title: "Settings",
    lead: "Where agents run and what they may spend. Appearance applies to every project.",
    body: [
      context.board
        ? h("div", { class: "columns" }, runCard(context), limitsCard(context))
        : h("p", { class: "note" }, "Approve a spec to set up runs for this project."),
      routesCards(context),
      h("div", { class: "columns" }, appearanceCard(), runnersCard(context)),
    ],
  };
}
