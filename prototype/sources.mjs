export function showSources(list, sources) {
  list.replaceChildren(...sources.map(({ title, url, topic, claim, origin, library }) => {
    const item = document.createElement("li");
    const link = document.createElement(url ? "a" : "span");
    link.textContent = claim || title;
    if (url) link.href = url;
    item.append(link);
    const details = [claim && title, topic, origin === "ai" ? "AI-suggested" : "Builder reference"].filter(Boolean);
    item.append(` · ${details.join(" · ")}`);
    if (library) {
      const original = document.createElement("a");
      original.textContent = "Open in Library";
      original.href = `library.html#${library}`;
      item.append(" · ", original);
    }
    return item;
  }));
}
