import { coordinatorRequest } from "./api.mjs";
import { choice, field, h } from "./dom.mjs";
import { routesCards } from "./routes.mjs";

const mats = ["green", "black", "blue", "cream"];

export function saved(name, usual = "") {
  try { return localStorage.getItem(`arachne:${name}`) || usual; } catch { return usual; }
}

export function save(name, value) {
  try { localStorage.setItem(`arachne:${name}`, value); } catch { /* Used until the page closes. */ }
}

export function offerUndo(message, undo) {
  const notice = h("div", { class: "card row", role: "status" }, message,
    h("button", { class: "button", onclick: async () => {
      if (await undo() !== false) notice.remove();
    } }, "Undo"));
  let timer;
  const clear = () => {
    if (!notice.contains(document.activeElement) && !notice.matches(":hover")) notice.remove();
  };
  const previous = document.getElementById("undo-action");
  previous?.remove();
  notice.id = "undo-action";
  notice.style.cssText = "position:fixed;bottom:1rem;right:1rem;z-index:50;max-width:90vw";
  document.body.append(notice);
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(clear, 8000);
  };
  schedule();
  notice.addEventListener("focusout", schedule);
  notice.addEventListener("mouseleave", schedule);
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
    const before = { mat: saved("mat", "green"), reduce: saved("reduce", "off"), text: saved("text", "off") };
    for (const name of Object.keys(before)) save(name, values.get(name) ?? "off");
    offerUndo("Appearance changed", () => {
      for (const [name, value] of Object.entries(before)) save(name, value);
      dispatchEvent(new Event("arachne:appearance"));
      for (const input of form.querySelectorAll("input")) input.checked = before[input.name] === input.value;
    });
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
      const saveLimits = limits => act("/api/attempts", { action: "limits", ...limits }, "limits");
      saveLimits(Object.fromEntries(values)).then(done => {
        if (done) offerUndo("Attempt limits saved", () => saveLimits(board.limits));
      });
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

function budgetCard({ board, act }) {
  const { amount, share, behavior, spent, unknown } = board.budget;
  return h("form", { class: "card form", "data-key": "budget", onsubmit: async event => {
    event.preventDefault();
    const values = new FormData(event.target);
    const saveBudget = data => act("/api/attempts", { action: "budget", ...data }, "budget");
    if (await saveBudget({ amount: Number(values.get("amount")), share: Number(values.get("share")), behavior: values.get("behavior") })) {
      offerUndo("Project budget saved", () => saveBudget({ amount, share, behavior }));
    }
  } },
  h("h2", {}, "Project budget"),
  h("p", {}, `$${spent.toFixed(2)} reported across all attempts. ${unknown} without cost reports.`),
  field("Project budget in USD", h("input", { type: "number", name: "amount", min: 0, max: 1000000, step: "0.01", value: amount, required: true }), "Zero turns the project budget off."),
  field("At this percentage", h("input", { type: "number", name: "share", min: 1, max: 100, value: share, required: true })),
  choice("radio", "behavior", "warn", "Warn me", behavior === "warn"),
  choice("radio", "behavior", "pause", "Pause work", behavior === "pause"),
  h("p", { class: "small muted" }, "The coordinator checks reported spend. Runners can go over before reporting. Raise the threshold to resume work."),
  h("button", { class: "primary" }, "Save project budget"));
}

function githubCard({ project }) {
  const answer = h("p", { role: "status" }, "Check the coordinator's GitHub account and repository permissions.");
  const check = h("button", { class: "button", type: "button", onclick: async () => {
    check.disabled = true;
    try {
      const access = await coordinatorRequest(`/api/projects?project=${project.id}&github=1`);
      answer.textContent = access.login
        ? `Signed in as ${access.login}. Repository permissions: ${access.permissions.join(", ") || "none reported"}. Token restrictions may further limit access.`
        : "Signed out. Public repositories are readable. Set AGENT_SDLC_GITHUB_TOKEN to publish.";
    } catch (error) {
      answer.textContent = error.message;
    } finally {
      check.disabled = false;
    }
  } }, "Check GitHub access");
  return h("section", { class: "card form" }, h("h2", {}, "GitHub"), answer, check);
}

export function settingsView(context) {
  const sections = [
    ["general", "General", context.board ? runCard(context) : h("p", {}, "Approve a spec to configure runs.")],
    ["appearance", "Appearance", appearanceCard()],
    ["runners", "Runners and models", [runnersCard(context), context.board && routesCards(context)]],
    ["budgets", "Budgets and limits", context.board ? [budgetCard(context), limitsCard(context)] : "Approve a spec to set limits."],
    ["github", "GitHub", githubCard(context)],
    ["sharing", "Library sharing", h("section", { class: "card stack" },
      h("h2", {}, "Library sharing"),
      h("p", {}, "Saved items are available to every project in this coordinator. Approve proposals in the Library before other projects can use them."),
      h("a", { class: "button", href: "#library" }, "Review Library proposals"))],
  ];
  const selected = context.route[1] || "general";
  return {
    title: "Settings",
    lead: "Where agents run and what they may spend. Appearance applies to every project.",
    tabs: h("nav", { class: "row", "aria-label": "Settings sections" }, sections.map(([id, title]) =>
      h("a", { class: "button", href: "#settings/" + id, "aria-current": selected === id && "page" }, title))),
    body: sections.map(([id, , content]) => h("div", { class: "stack", id: "settings-" + id }, content)),
  };
}
