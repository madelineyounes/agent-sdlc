import { coordinatorRequest } from "./coordinator-api.mjs";

const endpoint = "/api/library";
const kinds = {
  tool: "Tool", library: "Code library", api: "API", pattern: "Pattern",
  check: "Check template", prompt: "Agent prompt", reference: "Reference",
};
const find = id => document.querySelector(`#library-${id}`);
const [error, search, kind, list, proposals, form] =
  ["error", "search", "kind", "items", "proposals", "add"].map(find);
let items = [];

function line(tag, text, className) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}

function card(item) {
  const view = line("article", "", "issue-card");
  const title = line("h3", "");
  const name = line(item.url ? "a" : "span", item.title);
  if (item.url) name.href = item.url;
  title.append(name);
  const by = item.id ? `, saved by ${item.added_by === "arachne" ? "Arachne with your approval" : "you"}` : "";
  view.append(title, line("small", kinds[item.kind] + by));
  if (item.detail) view.append(line(item.kind === "check" ? "code" : "p", item.detail));
  if (item.reason) view.append(line("p", item.reason, "muted"));
  if (item.projects.length) view.append(line("small", `Used in ${item.projects.join(", ")}`));
  if (item.id) {
    view.id = item.id;
    view.tabIndex = -1;
  }
  return view;
}

function showItems() {
  const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
  const visible = items.filter(item => (!kind.value || item.kind === kind.value)
    && words.every(word => `${item.title} ${item.detail} ${item.url}`.toLowerCase().includes(word)));
  list.replaceChildren(...visible.map(card));
  find("status").textContent = items.length ? `${visible.length} of ${items.length}` : "Nothing saved yet.";
}

function render(data) {
  items = data.items;
  showItems();
  proposals.hidden = !data.proposals.length;
  proposals.querySelector("div").replaceChildren(...data.proposals.map(item => {
    const view = card(item);
    for (const [action, text, style] of [["save", "Save to Library", "primary"], ["decline", "Not now", "secondary"]]) {
      const button = line("button", text, style);
      button.type = "button";
      button.setAttribute("aria-label", `${text}: ${item.title}`);
      button.addEventListener("click", () => send({ action, origin: item.origin }));
      view.append(button);
    }
    return view;
  }));
}

async function send(body) {
  error.textContent = "";
  try {
    render(await coordinatorRequest(endpoint, body));
    return true;
  } catch (failure) {
    error.textContent = failure.message;
    return false;
  }
}

const options = () => Object.entries(kinds).map(([value, text]) => new Option(text, value));
kind.append(...options());
form.elements.kind.append(...options());
search.addEventListener("input", showItems);
kind.addEventListener("change", showItems);
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (await send({ action: "add", item: Object.fromEntries(new FormData(form)) })) form.reset();
});
await send();
document.getElementById(window.location.hash.slice(1))?.focus();
