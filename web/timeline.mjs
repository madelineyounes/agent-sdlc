// Pure timeline and estimate maths, kept apart from the page so it can be tested.
import { graphColumns, money } from "./format.mjs";

// Fewer finished tasks than this give no number, only a note that history is short.
export const ENOUGH = 3;
const MINUTE = 60_000;
const running = ["queued", "running"];

const time = text => (text ? Date.parse(text) : NaN);

function finishedWork(task) {
  return task.done || task.attempts[0]?.status === "succeeded";
}

// What past work measured: minutes and reported dollars per finished task, and all spend.
export function history(tasks) {
  const minutes = [];
  const dollars = [];
  let spent = 0;
  let reported = 0;
  let attempts = 0;
  for (const task of tasks) {
    let taken = 0;
    let cost = 0;
    let costKnown = task.attempts.length > 0;
    let timed = false;
    for (const attempt of task.attempts) {
      const start = time(attempt.created_at);
      const end = time(attempt.finished_at);
      if (Number.isFinite(start) && Number.isFinite(end)) {
        taken += Math.max(0, end - start) / MINUTE;
        timed = true;
      }
      if (!running.includes(attempt.status)) attempts += 1;
      if (attempt.dollars === null || attempt.dollars === undefined) costKnown = false;
      else {
        cost += attempt.dollars;
        spent += attempt.dollars;
        reported += 1;
      }
    }
    if (!finishedWork(task) || !timed) continue;
    minutes.push(taken);
    if (costKnown) dollars.push(cost);
  }
  return { minutes, dollars, spent, reported, attempts };
}

function quantile(sorted, part) {
  const at = (sorted.length - 1) * part;
  const below = Math.floor(at);
  return sorted[below] + (sorted[Math.min(below + 1, sorted.length - 1)] - sorted[below]) * (at - below);
}

// A range from the middle half of past values. Too few values give no number.
export function estimate(values) {
  const count = values.length;
  if (count < ENOUGH) return { count, enough: false };
  const sorted = [...values].sort((a, b) => a - b);
  const confidence = count < 6 ? "low" : count < 12 ? "medium" : "high";
  return { count, enough: true, confidence,
    low: quantile(sorted, 0.25), mid: quantile(sorted, 0.5), high: quantile(sorted, 0.75) };
}

function remainingWork(task) {
  return !finishedWork(task);
}

// Each unfinished task's share, rounded first so the parts add up to the total exactly.
export function breakdown(tasks, minutes, dollars) {
  const round = (range, step) => range.enough
    ? Object.fromEntries(["low", "mid", "high"].map(key => [key, Math.round(range[key] / step) * step]))
    : null;
  const each = { minutes: round(minutes, 1), dollars: round(dollars, 0.01) };
  const rows = tasks.filter(remainingWork).map(task => ({ task, ...each }));
  const sum = key => (each[key]
    ? Object.fromEntries(["low", "mid", "high"].map(part => [part, Math.round(rows.reduce((total, row) => total + row[key][part], 0) * 100) / 100]))
    : null);
  return { rows, total: { minutes: sum("minutes"), dollars: sum("dollars") } };
}

// Place past attempts where they happened, and later work after its prerequisites finish.
export function schedule(tasks, now, minutes) {
  const order = graphColumns(tasks).flat();
  const known = new Map(tasks.map(task => [task.id, task]));
  const finish = new Map();
  const rows = [];
  for (const task of order) {
    const bars = task.attempts.filter(attempt => Number.isFinite(time(attempt.created_at))).map(attempt => ({
      start: time(attempt.created_at),
      end: Number.isFinite(time(attempt.finished_at)) ? time(attempt.finished_at) : now,
      status: attempt.status,
    })).reverse();
    const lastEnd = bars.length ? Math.max(...bars.map(bar => bar.end)) : -Infinity;
    const latest = task.attempts[0];
    let planned = null;
    let note = "";
    if (finishedWork(task)) {
      finish.set(task.id, lastEnd);
    } else if (!minutes.enough) {
      note = "Not estimated yet";
      finish.set(task.id, Infinity);
    } else {
      const length = minutes.mid * MINUTE;
      const after = task.prerequisites.filter(id => known.has(id) && !known.get(id).done)
        .map(id => finish.get(id) ?? Infinity);
      if (after.includes(Infinity)) note = "Not estimated: a prerequisite has no estimate";
      else if (running.includes(latest?.status)) {
        planned = { start: now, end: Math.max(now + MINUTE, time(latest.created_at) + length) };
      } else {
        const start = Math.max(now, ...after);
        planned = { start, end: start + length };
        if (latest?.status === "needs_input" && !latest.decision?.answer) note = "Starts after your decision";
        else if (task.blockers?.some(([kind]) => kind === "decision")) note = "Starts after a decision";
      }
      finish.set(task.id, planned ? planned.end : Infinity);
    }
    rows.push({ task, bars, planned, note });
  }
  const points = rows.flatMap(({ bars, planned }) => [...bars.flatMap(bar => [bar.start, bar.end]), ...(planned ? [planned.start, planned.end] : [])]);
  const from = Math.min(now, ...points);
  const to = Math.max(now + MINUTE, ...points);
  const ends = [...finish.values()];
  const done = ends.length > 0 && ends.every(Number.isFinite) ? Math.max(...ends) : null;
  return { rows, from, to, finish: done };
}

const steps = [5, 15, 30, 60, 180, 360, 720, 1440, 2880, 10080].map(step => step * MINUTE);

// Evenly spaced marks for the time axis, at most eight of them.
export function ticks(from, to, minimum = 0) {
  const step = steps.find(each => each >= minimum && (to - from) / each <= 8) ?? Math.ceil((to - from) / 8 / steps.at(-1)) * steps.at(-1);
  const marks = [];
  for (let at = Math.ceil(from / step) * step; at <= to; at += step) marks.push(at);
  return { step, marks };
}

export function minutesText(minutes) {
  const whole = Math.round(minutes);
  if (whole < 1) return "under a minute";
  if (whole < 60) return `${whole} min`;
  if (whole < 1440) return `${Math.floor(whole / 60)} h${whole % 60 ? ` ${whole % 60} min` : ""}`;
  return `${(whole / 1440).toFixed(1)} days`;
}

// What the waiting work may take, for a decision. How each answer changes it is not known.
export function waitingCost(tasks, blocked) {
  const past = history(tasks);
  const minutes = estimate(past.minutes);
  const dollars = estimate(past.dollars);
  const { total } = breakdown(blocked, minutes, dollars);
  const parts = [total.minutes && `${minutesText(total.minutes.low)} to ${minutesText(total.minutes.high)} of agent time`,
    total.dollars && `${money(total.dollars.low)} to ${money(total.dollars.high)}`].filter(Boolean);
  const what = parts.length ? `About ${parts.join(" and ")} once answered.` : "Too little history to estimate it.";
  return `${what} How each answer would change time or cost is not known yet.`;
}
