import { coordinatorRequest } from "./api.mjs";
import { h, replaceView } from "./dom.mjs";
import { libraryView } from "./library.mjs";
import { emptyState, loadingState } from "./shell.mjs";

// Library on its own, for Welcome, where no project is open.
const app = document.querySelector("#app");
const failure = document.querySelector("#failure");
const context = {
  library: [], proposals: [], local: {},
  fail: error => { failure.textContent = error.message; },
  say: text => { document.querySelector("#status").textContent = text; },
  paint(finished = "") {
    failure.textContent = "";
    const view = libraryView(context);
    replaceView(app, [h("div", {}, h("h1", { tabindex: -1 }, view.title), h("p", { class: "muted" }, view.lead)), view.body], finished);
  },
};

app.replaceChildren(loadingState());
try {
  const { items, proposals } = await coordinatorRequest("/api/library");
  Object.assign(context, { library: items, proposals });
  context.paint();
  document.getElementById(location.hash.slice(1))?.focus();
} catch (error) {
  app.replaceChildren(h("h1", {}, "Library did not open"),
    emptyState("Your saved work is safe", error.message, h("a", { class: "primary", href: "/web/index.html" }, "All projects")));
}
