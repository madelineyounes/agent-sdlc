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

export function usedIn(source, { spec, board, sketch }) {
  const same = item => item.title === source.title && item.url === source.url;
  const places = [];
  if (spec?.approved?.sources.some(same)) places.push({ label: `Spec revision ${spec.approved.number}`, href: "#specs" });
  const { latest } = spec ?? {};
  if (latest && latest.number !== spec.approved?.number && latest.sources.some(same)) {
    places.push({ label: `Spec draft ${latest.number}`, href: "#specs" });
  }
  if (!URL.canParse(source.url)) return places;
  const url = new URL(source.url).href;
  const cites = (...texts) => texts.some(text => (text?.match(/https?:\/\/[^\s<>"'()[\]]+/g) ?? []).some(link =>
    [link, link.replace(/[.,;!?]+$/, "")].some(candidate => URL.canParse(candidate) && new URL(candidate).href === url)));
  for (const task of board?.tasks ?? []) {
    if (cites(task.title, task.goal, task.issue_draft?.body)) {
      places.push({ label: `Task: ${task.title}`, href: `#roadmap/${task.id}` });
    }
    for (const { decision } of task.attempts) {
      if (decision?.answer && cites(decision.question.question, decision.answer, decision.reason)) {
        places.push({ label: `Decision: ${decision.question.question}`, href: "#needs/history" });
      }
    }
  }
  const groups = sketch?.content.groups ?? [];
  const cited = new Set();
  for (const { id, text } of sketch?.content.nodes ?? []) {
    if (!cites(text)) continue;
    const matches = groups.filter(group => group.nodes.includes(id));
    for (const group of matches) {
      if (cited.has(group)) continue;
      cited.add(group);
      places.push({ label: `Brainstorm: ${group.name}`, href: `#brainstorm/${id}` });
    }
    if (matches.length) continue;
    places.push({ label: `Brainstorm: ${text.split("\n")[0]}`, href: id ? `#brainstorm/${id}` : "#brainstorm" });
  }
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
