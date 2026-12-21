import { h } from "./dom.mjs";

const bullet = /^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$/;
const inline = /`([^`]+)`|\*\*([^*]+)\*\*|!?\[([^\]]*)\]\(([^)\s]+)[^)]*\)|(https?:\/\/[^\s<>)]+)/g;

// Split Markdown into blocks. Anything unusual stays readable as plain text.
export function markdownBlocks(text) {
  const blocks = [];
  const lines = text.replace(/\r/g, "").replace(/<!--[\s\S]*?(?:-->|$)/g, "").split("\n");
  let open = null;
  const add = block => { blocks.push(block); open = block; };
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const fence = /^\s*(```+|~~~+)/.exec(line);
    if (fence) {
      const body = [];
      while (++index < lines.length && !lines[index].trim().startsWith(fence[1])) body.push(lines[index]);
      add({ kind: "code", text: body.join("\n") });
      open = null;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*?)\s*#*$/.exec(line);
    const item = bullet.exec(line);
    if (!line.trim()) open = open?.kind === "list" ? open : null;
    else if (heading) { add({ kind: "heading", level: heading[1].length, text: heading[2] }); open = null; }
    else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) open = null;
    else if (/^\s*\|.*\|\s*$/.test(line)) {
      const cells = line.trim().slice(1, -1).split(/(?<!\\)\|/).map(cell => cell.trim());
      if (open?.kind !== "table") add({ kind: "table", rows: [] });
      if (!cells.every(cell => /^:?-+:?$/.test(cell))) open.rows.push(cells);
    } else if (item) {
      const box = /^\[([ xX])\]\s+(.*)$/.exec(item[2]);
      if (open?.kind !== "list") add({ kind: "list", items: [] });
      open.items.push({ depth: Math.floor(item[1].length / 2), text: box ? box[2] : item[2], done: box ? box[1] !== " " : null });
    } else if (open?.kind === "list") open.items.at(-1).text += ` ${line.trim()}`;
    else if (open?.kind === "text") open.text += ` ${line.trim()}`;
    else add({ kind: "text", text: line.trim().replace(/^>\s?/, "") });
  }
  return blocks;
}

function address(target, base) {
  try {
    const url = new URL(target, base);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function words(text, base) {
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(inline)) {
    parts.push(text.slice(end, match.index));
    const [whole, code, strong, label, target, bare] = match;
    const href = (target || bare) && address(target ?? bare, base);
    if (code) parts.push(h("code", {}, code));
    else if (strong) parts.push(h("strong", {}, strong));
    else if (href) parts.push(h("a", { href, rel: "noreferrer" }, label || bare || target));
    else parts.push(label ?? whole);
    end = match.index + whole.length;
  }
  return [...parts, text.slice(end)];
}

export function markdown(text, base) {
  return h("div", { class: "document" }, markdownBlocks(text).map(block => {
    if (block.kind === "code") return h("pre", {}, block.text);
    // The page has its own h1 and h2, so a document's headings start below them.
    if (block.kind === "heading") return h(`h${Math.min(6, block.level + 2)}`, {}, words(block.text, base));
    if (block.kind === "text") return h("p", {}, words(block.text, base));
    if (block.kind === "table") {
      const [head = [], ...rows] = block.rows;
      return h("div", { class: "scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, head.map(cell => h("th", { scope: "col" }, words(cell, base))))),
        h("tbody", {}, rows.map(row => h("tr", {}, row.map(cell => h("td", {}, words(cell, base))))))));
    }
    return h("ul", {}, block.items.map(({ depth, text: item, done }) => h("li", { style: depth ? `margin-left: ${Math.min(depth, 5) * 20}px` : null },
      done !== null && h("span", { class: done ? "good" : "muted" }, done ? "Done: " : "To do: "), words(item, base))));
  }));
}
