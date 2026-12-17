export function showSources(list, sources) {
  list.replaceChildren(...sources.map(({ title, url, topic, claim, origin }) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.textContent = claim || title;
    link.href = url;
    item.append(link);
    const details = [claim && title, topic, origin === "ai" ? "AI-suggested" : "Builder reference"].filter(Boolean);
    item.append(` · ${details.join(" · ")}`);
    return item;
  }));
}
