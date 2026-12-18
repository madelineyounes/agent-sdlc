// Code map: pick a file to see what a change to it could reach. Sample data.
(() => {
  // Attempts editing a file now, and the task or decision each file came from.
  const running = { "items.ts": "#13", PantryList: "#15", SearchBar: "#15", "search.ts": "#15" };
  const from = {
    BarcodeScanner: "T-07 Barcode scan",
    "lookup.ts": "T-07 Barcode scan, decision D-12",
    "items.ts": "T-06 Item list API",
    "store.ts": "T-04 Item storage",
    PantryList: "T-10 Pantry search (editing)",
    SearchBar: "T-10 Pantry search",
    "search.ts": "T-10 Pantry search",
    ReminderBanner: "T-09 Expiry reminders (planned)",
    "reminders.ts": "T-09 Expiry reminders (planned)",
    "dates.ts": "T-08 Expiry date storage (paused)",
    "Open Food Facts": "Decision D-12",
  };
  const planned = ["ReminderBanner", "reminders.ts"];
  let mode = "impact";
  let selected = "store.ts";
  const all = (selector) => [...document.querySelectorAll(selector)];

  function reach(file) {
    const edges = all("[data-edge]").map((edge) => edge.dataset.edge.split("|"));
    const steps = new Map([[file, 0]]);
    for (const [name, step] of steps) {
      for (const [user, used] of edges) if (used === name && !steps.has(user)) steps.set(user, step + 1);
    }
    return steps;
  }

  function list(slot, names) {
    const parts = names.flatMap((name) => {
      const bold = document.createElement("b");
      bold.textContent = name;
      return [bold, document.createElement("br")];
    });
    slot.replaceChildren(...(parts.length ? parts : ["Nothing"]));
  }

  function note(names) {
    if (planned.includes(selected)) return "This is planned for T-09 and isn't built yet.";
    if (selected === "Open Food Facts") return "This is outside your code. If its API changes, these files could break.";
    const attempts = [...new Set(names.map((name) => running[name]).filter(Boolean))].sort();
    if (attempts.length) {
      const own = running[selected];
      const others = attempts.filter((attempt) => attempt !== own);
      if (!others.length) return `${own} is editing this now. No other running attempt relies on it.`;
      return `${others.join(" and ")} ${others.length > 1 ? "are" : "is"} working on code that relies on this. A change here could break their work.`;
    }
    if (names.some((name) => planned.includes(name))) return "No running attempt relies on this. T-09 is planned and will.";
    return "No running attempt relies on this, so a task can change it now.";
  }

  function draw() {
    const view = document.querySelector(".mapview");
    if (!view) return;
    view.classList.toggle("impact", mode === "impact");
    all("[data-mode]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.mode === mode)));
    all("[data-show]").forEach((part) => { part.hidden = part.dataset.show !== mode; });
    const steps = reach(selected);
    all(".node").forEach((node) => {
      const name = node.dataset.file;
      const sub = node.querySelector(".sub");
      node.dataset.label ??= sub.textContent;
      const step = steps.get(name);
      const kind = step === undefined ? "out" : ["sel", "one"][step] ?? "far";
      node.classList.remove("sel", "one", "far", "out");
      node.classList.add(kind);
      node.setAttribute("aria-pressed", String(mode === "impact" && kind === "sel"));
      const words = { sel: "you change", one: "uses it", far: "reached" }[kind];
      const tail = running[name] ? ` · ${running[name]}` : "";
      sub.textContent = mode === "impact" && words ? words + tail : node.dataset.label;
    });
    all("[data-edge]").forEach((edge) => {
      edge.classList.toggle("hot", steps.has(edge.dataset.edge.split("|")[1]));
    });
    const names = [...steps.keys()];
    const out = (key) => document.querySelector(`[data-out="${key}"]`);
    out("name").textContent = selected;
    list(out("one"), names.filter((name) => steps.get(name) === 1));
    list(out("far"), names.filter((name) => steps.get(name) > 1));
    out("from").textContent = from[selected] ?? "No task recorded";
    out("note").textContent = note(names);
  }

  document.addEventListener("click", (event) => {
    const node = event.target.closest(".node");
    const button = event.target.closest("[data-mode]");
    if (node) { selected = node.dataset.file; mode = "impact"; }
    else if (button) mode = button.dataset.mode;
    else return;
    draw();
  });

  if (location.hash === "#lookup") selected = "lookup.ts";
  // The screen is drawn by dc-runtime.js, so wait for the map to appear.
  const wait = setInterval(() => {
    if (!document.querySelector(".mapview .node")) return;
    clearInterval(wait);
    draw();
  }, 30);
})();
