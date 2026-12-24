import { h, webLink } from "./dom.mjs";

// Group sources by topic, alphabetically, with sources that have no topic last.
export function topicGroups(sources) {
  const groups = new Map();
  sources.forEach((source, index) => {
    const topic = source.topic?.trim() ?? "";
    if (!groups.has(topic)) groups.set(topic, []);
    groups.get(topic).push({ source, index });
  });
  return [...groups].sort(([one], [two]) => Number(!one) - Number(!two) || one.localeCompare(two))
    .map(([topic, rows]) => ({ topic, rows }));
}

// Which spec revisions cite a source: the approved one, and a newer draft.
export function usedIn(source, spec) {
  const same = item => item.title === source.title && item.url === source.url;
  const places = [];
  if (spec?.approved?.sources.some(same)) places.push(`Spec revision ${spec.approved.number}`);
  const { latest } = spec ?? {};
  if (latest && latest.number !== spec.approved?.number && latest.sources.some(same)) places.push(`Spec draft ${latest.number}`);
  return places;
}

export function siteName(url) {
  return URL.canParse(url) ? new URL(url).host : "";
}

// A source as a list item: the claim it supports, linked to where it came from.
export function sourceItem({ title, url, topic, claim, origin, library }, libraryLink) {
  const details = [claim && title, topic, origin === "ai" ? "AI suggestion" : "Added by you"].filter(Boolean);
  return h("li", {}, url ? webLink(url, claim || title) : h("span", {}, claim || title), ` · ${details.join(" · ")}`,
    library && [" · ", h("a", { href: libraryLink(library) }, "Open in Library")]);
}
