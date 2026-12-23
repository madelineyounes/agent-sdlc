// Pure helpers for frames and themes, kept apart from the page so they can be tested.

// One line of a frame: "# Title", "[Button]", "Label: value", "- item | detail", "! notice", or text.
export function parseLines(text) {
  return text.split("\n").map(line => line.trim()).filter(Boolean).map(line => {
    if (line.startsWith("#")) return { kind: "heading", text: line.replace(/^#+\s*/, "") };
    if (/^\[.*\]$/.test(line)) return { kind: "button", text: line.slice(1, -1).trim() };
    if (line.startsWith("!")) return { kind: "notice", text: line.slice(1).trim() };
    if (/^[-*]\s/.test(line)) {
      const [item, detail = ""] = line.slice(2).split("|").map(part => part.trim());
      return { kind: "row", text: item, value: detail };
    }
    const field = line.match(/^([^:]{1,40}):\s*(.*)$/);
    return field ? { kind: "field", text: field[1].trim(), value: field[2] } : { kind: "text", text: line };
  });
}

export function frameId(name, taken) {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 32) || "frame";
  let key = base;
  for (let number = 2; taken.includes(key); number += 1) key = `${base}-${number}`;
  return key;
}

export function frameGroups(frames) {
  const groups = new Map();
  for (const frame of frames) {
    const flow = frame.flow || "";
    if (!groups.has(flow)) groups.set(flow, []);
    groups.get(flow).push(frame);
  }
  return [...groups];
}

export function framePosition(frame, index) {
  return { x: frame.x ?? (index % 3) * 264, y: frame.y ?? Math.floor(index / 3) * 420 };
}

export function moveFrame(frames, id, x, y) {
  const bound = value => Math.max(0, Math.min(6000, Math.round(value)));
  return frames.map(frame => frame.id === id ? { ...frame, x: bound(x), y: bound(y) } : frame);
}

export function reorderFrame(frames, id, direction) {
  const index = frames.findIndex(frame => frame.id === id);
  const frame = frames[index];
  if (!frame) return frames;
  const peers = frames.map((item, i) => (item.flow || "") === (frame.flow || "") ? i : -1).filter(i => i >= 0);
  const target = peers[peers.indexOf(index) + direction];
  if (target === undefined) return frames;
  const ordered = [...frames];
  [ordered[index], ordered[target]] = [ordered[target], ordered[index]];
  return ordered;
}

const hex = rgb => `#${rgb.map(value => Math.round(value).toString(16).padStart(2, "0")).join("")}`;
const rgbOf = colour => [1, 3, 5].map(start => parseInt(colour.slice(start, start + 2), 16));
const mix = (a, b, amount) => a.map((value, index) => value + (b[index] - value) * amount);

function luminance(rgb) {
  const [r, g, b] = rgb.map(value => {
    const part = value / 255;
    return part <= 0.03928 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

// WCAG contrast ratio between two #rrggbb colours.
export function contrast(first, second) {
  const [light, dark] = [luminance(rgbOf(first)), luminance(rgbOf(second))].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

export function onColour(background) {
  return contrast(background, "#ffffff") >= contrast(background, "#111111") ? "#ffffff" : "#111111";
}

// Where a theme is hard to read, in words. Empty when it reads well.
export function readability(theme) {
  const problems = [];
  if (contrast(theme.text, theme.page) < 4.5) problems.push("Text is hard to read on the page colour.");
  if (contrast(theme.primary, theme.page) < 3) problems.push("Buttons are hard to see on the page colour.");
  return problems;
}

const saturation = rgb => (Math.max(...rgb) - Math.min(...rgb)) / 255;

function hue([r, g, b]) {
  const high = Math.max(r, g, b);
  const range = high - Math.min(r, g, b);
  if (!range) return 0;
  const turn = high === r ? (g - b) / range : high === g ? 2 + (b - r) / range : 4 + (r - g) / range;
  return (turn * 60 + 360) % 360;
}

function darkenUntil(rgb, page, ratio) {
  let colour = rgb;
  for (let step = 0; step < 12 && contrast(hex(colour), page) < ratio; step += 1) colour = mix(colour, [0, 0, 0], 0.15);
  return colour;
}

// Make a theme from an image's RGBA pixels: the common colours, made readable.
export function photoTheme(pixels, name = "photo") {
  const buckets = new Map();
  for (let index = 0; index + 3 < pixels.length; index += 4) {
    if (pixels[index + 3] < 128) continue;
    const rgb = [pixels[index], pixels[index + 1], pixels[index + 2]];
    const key = rgb.map(value => value >> 4).join(",");
    const bucket = buckets.get(key) ?? { count: 0, sum: [0, 0, 0] };
    bucket.count += 1;
    bucket.sum = bucket.sum.map((value, part) => value + rgb[part]);
    buckets.set(key, bucket);
  }
  const common = [...buckets.values()].sort((a, b) => b.count - a.count).slice(0, 12)
    .map(({ count, sum }) => sum.map(value => value / count));
  if (!common.length) return null;
  const byLight = [...common].sort((a, b) => luminance(b) - luminance(a));
  const page = hex(mix(byLight[0], [255, 255, 255], 0.8));
  let text = hex(mix(byLight.at(-1), [0, 0, 0], 0.6));
  if (contrast(text, page) < 7) text = "#1a1a1a";
  const vivid = [...common].sort((a, b) => saturation(b) - saturation(a));
  const primary = darkenUntil(vivid[0], page, 3);
  const distance = rgb => Math.min(Math.abs(hue(rgb) - hue(vivid[0])), 360 - Math.abs(hue(rgb) - hue(vivid[0])));
  const apart = vivid.find(rgb => saturation(rgb) > 0.15 && distance(rgb) > 40) ?? vivid[1] ?? vivid[0];
  return {
    name: `From ${name}`.slice(0, 80), source: `From a photo: ${name}`.slice(0, 200),
    page, text, primary: hex(primary), accent: hex(darkenUntil(apart, page, 3)),
    line: hex(mix(rgbOf(page), rgbOf(text), 0.15)), font: "system", corners: 12,
  };
}
