"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Component, type ReactNode, useId, useMemo, useState } from "react";
import { BUTTON, FIELD } from "@/components/button";
import { LINK } from "@/components/fact";
import { useToday } from "@/components/when";
import type { Graph, Link as Fact } from "@/lib/schema";
import { after, began, between, changes, counts, ended } from "./days";

// It draws with WebGL, which only a browser has.
const Canvas = dynamic(() => import("./canvas"), { ssr: false });

const MOST_LISTED = 200;

/**
 * What counted on one day, as a picture and as a list. The list says everything that the picture
 * shows, for those who cannot see it or have no mouse.
 */
export function Picture({ graph, today: guess }: { graph: Graph; today: string }) {
  const { things, links } = graph;
  const router = useRouter();
  const today = useToday(guess);
  const [picked, setDay] = useState<string | null>(null);
  const day = picked ?? today;
  const [chosen, setChosen] = useState<number | null>(null);
  const [looked, setLooked] = useState<string | null>(null);

  const changed = useMemo(() => changes(links), [links]);
  const first = [changed[0] ?? today, today].sort()[0] ?? today;
  const last = [changed.at(-1) ?? today, today].sort()[1] ?? today;
  const facts = useMemo(() => links.filter((link) => counts(link, day)), [links, day]);
  const shown = useMemo(() => new Set(facts.map(({ handle }) => handle)), [facts]);

  const thing = things.find(({ id }) => id === chosen);
  const about = (link: Fact) => !thing || link.subject === thing.id || link.object === thing.id;
  const listed = facts.filter(about);
  const over = links.filter((link) => ended(link, day) && !shown.has(link.handle) && about(link));
  const many = `${listed.length} ${listed.length === 1 ? "fact" : "facts"}`;

  return (
    <>
      <Days {...{ day, setDay, first, last, today, changed }} />
      <div className="mt-6 grid items-start gap-x-8 gap-y-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div>
          <div className="h-[24rem] border border-rule sm:h-[32rem]">
            <WithoutPicture>
              <Canvas
                graph={graph}
                shown={shown}
                chosen={chosen}
                onChoose={setChosen}
                onLook={setLooked}
                onOpen={(handle) => router.push(`/source/${handle}`)}
              />
            </WithoutPicture>
          </div>
          <Legend />
          <p aria-hidden className="mt-2 min-h-12 text-faded pointer-coarse:hidden">
            {links.find(({ handle }) => handle === looked)?.statement ??
              "Point at a line to read the fact, and click it to see where it comes from."}
          </p>
        </div>
        <section aria-labelledby="facts">
          <Find things={things} thing={thing?.name ?? ""} onFind={setChosen} />
          <h2 id="facts" aria-live="polite" className="mt-4 font-medium">
            {many} {thing && <>about {thing.name} </>}on {day}
          </h2>
          <ul
            tabIndex={0}
            aria-labelledby="facts"
            className="mt-2 max-h-[26rem] overflow-y-auto border-t border-rule"
          >
            {over.map((fact) => (
              <Row key={fact.handle} fact={fact} note="ended" />
            ))}
            {listed.slice(0, MOST_LISTED).map((fact) => (
              <Row key={fact.handle} fact={fact} note={began(fact, day) ? "began" : undefined} />
            ))}
          </ul>
          {listed.length > MOST_LISTED && (
            <p className="mt-2 text-faded">
              {listed.length - MOST_LISTED} more. Find a thing to see all of its facts.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

/** Some browsers have no WebGL, and some turn it off. The list works in all of them. */
class WithoutPicture extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <p className="p-6 text-faded">
        This browser cannot draw the picture, because it needs WebGL 2. The list has the same facts.
      </p>
    );
  }
}

function Row({ fact, note }: { fact: Fact; note?: "began" | "ended" }) {
  return (
    <li className="flex items-baseline justify-between gap-3 border-b border-rule px-3 py-2 odd:bg-bar">
      <Link
        href={`/source/${fact.handle}`}
        className={`min-w-0 break-words ${note === "ended" ? "text-faded line-through" : LINK}`}
      >
        {fact.statement}
      </Link>
      <span className="shrink-0 font-mono text-sm text-faded">
        {note ? (
          <span className={note === "ended" ? "text-red" : "text-stamp"}>{note}</span>
        ) : (
          fact.approved && "approved"
        )}
      </span>
    </li>
  );
}

/** The slider over time. The marks above it are the days on which something changed. */
function Days({
  day,
  setDay,
  first,
  last,
  today,
  changed,
}: {
  day: string;
  setDay: (day: string) => void;
  first: string;
  last: string;
  today: string;
  changed: string[];
}) {
  const id = useId();
  const most = between(first, last);
  const before = changed.findLast((one) => one < day);
  const next = changed.find((one) => one > day);
  if (most === 0) return null;
  return (
    <div className="mt-6 grid gap-x-6 gap-y-3 bg-bar px-4 py-3 md:grid-cols-[auto_minmax(0,1fr)_auto] md:items-center">
      <label htmlFor={id}>
        What counted on <span className="font-mono">{day}</span>
      </label>
      <div>
        <div aria-hidden className="relative h-2">
          {changed.map((one) => (
            <span
              key={one}
              className={`absolute bottom-0 h-2 w-px ${one === day ? "bg-stamp" : "bg-faded"}`}
              // The middle of the handle stays half its width away from both ends.
              style={{
                left: `calc(8px + (100% - 16px) * ${between(first, one) / most})`,
              }}
            />
          ))}
        </div>
        <input
          id={id}
          type="range"
          min={0}
          max={most}
          value={between(first, day)}
          aria-valuetext={day}
          onChange={(event) => setDay(after(first, event.target.valueAsNumber))}
          className="block h-6 w-full cursor-pointer accent-stamp"
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <Jump to={before} go={setDay}>
          Change before
        </Jump>
        <Jump to={next} go={setDay}>
          Change after
        </Jump>
        <Jump to={day === today ? undefined : today} go={setDay}>
          Today
        </Jump>
      </div>
    </div>
  );
}

function Jump({ to, go, children }: { to?: string; go: (day: string) => void; children: string }) {
  return (
    <button
      type="button"
      aria-disabled={!to}
      title={to}
      onClick={() => to && go(to)}
      className={BUTTON.plain}
    >
      {children}
    </button>
  );
}

function Find({
  things,
  thing,
  onFind,
}: {
  things: Graph["things"];
  thing: string;
  onFind: (id: number | null) => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const find = (name: string) => {
    const found = things.find((one) => one.name.toLowerCase() === name.trim().toLowerCase());
    // The chosen thing says itself what belongs into the field.
    setTyped(found ? null : name);
    if (found) onFind(found.id);
    else if (!name) onFind(null);
  };
  return (
    <div className="flex gap-2">
      <label className="flex min-w-0 flex-1 items-center gap-2 text-faded">
        Thing
        <input
          list={id}
          value={typed ?? thing}
          placeholder="Everything"
          onChange={(event) => find(event.target.value)}
          className={`${FIELD} w-full min-w-0`}
        />
      </label>
      <datalist id={id}>
        {things.map((one) => (
          <option key={one.id} value={one.name}>
            {one.kind}
          </option>
        ))}
      </datalist>
      {thing && (
        <button type="button" onClick={() => find("")} className={BUTTON.plain}>
          Show all
        </button>
      )}
    </div>
  );
}

const Legend = () => (
  <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-faded">
    <li className="flex items-center gap-2">
      <span aria-hidden className="w-8 border-t-3 border-stamp" />a person approved it
    </li>
    <li className="flex items-center gap-2">
      <span aria-hidden className="w-8 border-t-2 border-dashed border-faded" />
      nobody has reviewed it
    </li>
  </ul>
);
