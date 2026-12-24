import type { Link } from "@/lib/schema";

// Days are written as 2026-12-24, so comparing the text compares the days.

/** Would a recall have found this fact on that day? */
export const counts = ({ days }: Link, day: string) =>
  days.some(([from, end]) => from <= day && (end === null || day < end));

export const began = ({ days }: Link, day: string) => days.some(([from]) => from === day);
export const ended = ({ days }: Link, day: string) => days.some(([, end]) => end === day);

/** Every day on which a fact began or stopped to count, the oldest first. */
export const changes = (links: Link[]) =>
  [...new Set(links.flatMap(({ days }) => days.flat()).filter((day) => day !== null))].sort();

const DAY = 24 * 60 * 60 * 1000;

export const between = (first: string, last: string) =>
  Math.round((Date.parse(last) - Date.parse(first)) / DAY);

export const after = (first: string, days: number) =>
  new Date(Date.parse(first) + days * DAY).toISOString().slice(0, 10);
