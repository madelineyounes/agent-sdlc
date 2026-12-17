import { coordinatorRequest } from "./coordinator-api.mjs";

// Turn a select into a menu that inserts one saved Library item at a time.
export async function fillLibraryChoices(select, wanted, insert) {
  const { items } = await coordinatorRequest("/api/library");
  const choices = items.filter(wanted);
  select.disabled = !choices.length;
  select.replaceChildren(
    new Option(choices.length ? "Choose an item" : "Nothing saved yet", ""),
    ...choices.map(({ id, title }) => new Option(title, id)),
  );
  select.addEventListener("change", () => {
    const item = choices.find(({ id }) => id === select.value);
    select.value = "";
    if (item) insert(item);
  });
}
