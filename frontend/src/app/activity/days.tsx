"use client";

import { useState } from "react";
import type { Day } from "@/lib/schema";

const many = (count: number, one: string) =>
  `${count.toLocaleString("en")} ${one}${count === 1 ? "" : "s"}`;

/** Questions by day. One stop for the Tab key, then the arrow keys walk through the days. */
export function Days({ days }: { days: Day[] }) {
  const [chosen, setChosen] = useState<number | null>(null);
  const most = Math.max(1, ...days.map(({ recalls }) => recalls));
  const sum = (key: "recalls" | "tokens") => days.reduce((all, day) => all + day[key], 0);
  const day = chosen === null ? undefined : days[chosen];
  const last = days.length - 1;
  const move = (key: string) => {
    const now = chosen ?? last;
    const next = { ArrowLeft: now - 1, ArrowRight: now + 1, Home: 0, End: last }[key];
    if (next === undefined) return false;
    setChosen(Math.min(last, Math.max(0, next)));
    return true;
  };
  return (
    <>
      <p aria-live="polite" className="text-lg">
        {day ? (
          <>
            <span className="font-mono">{day.day}</span>: {many(day.recalls, "question")},{" "}
            {many(day.tokens, "token")}
          </>
        ) : (
          <>
            {many(sum("recalls"), "question")} in {days.length} days. The answers added{" "}
            {many(sum("tokens"), "token")} to what the agents read.
          </>
        )}
      </p>
      <div
        role="group"
        aria-label="Questions by day. Use the arrow keys."
        tabIndex={0}
        onKeyDown={(event) => move(event.key) && event.preventDefault()}
        onFocus={(event) => event.target.matches(":focus-visible") && setChosen(last)}
        onBlur={() => setChosen(null)}
        onPointerLeave={() => setChosen(null)}
        className="relative mt-4 flex h-40 items-end gap-0.5 border-b border-faded"
      >
        <span className="absolute top-0 left-0 font-mono text-sm leading-none text-faded">
          {most}
        </span>
        {days.map(({ day, recalls }, index) => (
          <div
            key={day}
            onPointerEnter={() => setChosen(index)}
            className={`flex h-full flex-1 items-end justify-center ${index === chosen ? "bg-bar" : ""}`}
          >
            <div
              className={`w-full max-w-6 rounded-t ${recalls ? "min-h-1" : ""} ${index === chosen ? "bg-ink" : "bg-stamp"}`}
              // The number at the top needs some room of its own.
              style={{ height: `${(recalls / most) * 85}%` }}
            />
          </div>
        ))}
      </div>
      <div aria-hidden className="mt-1 flex justify-between font-mono text-sm text-faded">
        <span>{days[0]?.day}</span>
        <span>{days[last]?.day}</span>
      </div>
      <details className="mt-3">
        <summary className="cursor-pointer text-faded">The same as a table</summary>
        <table className="mt-2 text-left font-mono text-sm">
          <thead className="text-faded">
            <tr>
              <th className="pr-8 font-normal">Day (UTC)</th>
              <th className="pr-8 text-right font-normal">Questions</th>
              <th className="text-right font-normal">Tokens</th>
            </tr>
          </thead>
          <tbody>
            {days.map(({ day, recalls, tokens }) => (
              <tr key={day}>
                <td className="pr-8">{day}</td>
                <td className="pr-8 text-right">{recalls}</td>
                <td className="text-right">{tokens.toLocaleString("en")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </>
  );
}
