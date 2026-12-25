"use client";

import Link from "next/link";
import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { BUTTON } from "@/components/button";
import { LINK, Quote, Statement } from "@/components/fact";
import { type Decision, useSigning } from "@/components/sign";
import { When } from "@/components/when";
import type { FactView, InboxItem } from "@/lib/schema";
import { Edit } from "./edit";

/**
 * One fact at a time, beside the words it rests on and what it contradicts. Decisions are only
 * marked here. They count when all of them are signed at the end.
 */
export function Review({
  items,
  lookOnly,
}: {
  items: [InboxItem, ...InboxItem[]];
  /** Why this person cannot decide, if they cannot. */
  lookOnly: ReactNode;
}) {
  const region = useRef<HTMLDivElement>(null);
  const [marks, setMarks] = useState<Record<string, Decision>>({});
  const [current, setCurrent] = useState(items[0].fact.handle);
  const [editing, setEditing] = useState(false);
  const { sign, window } = useSigning(() => setMarks({}));

  // The keys work while the focus is in this region, and nowhere else. A decision can take away the
  // button that had the focus, so it comes back here after each one.
  useEffect(() => {
    if (!editing) region.current?.focus({ preventScroll: true });
  }, [current, editing, marks]);

  const at = Math.max(
    0,
    items.findIndex(({ fact }) => fact.handle === current),
  );
  const item = items[at] ?? items[0];
  const { fact } = item;
  const mark = marks[fact.handle];
  const ends = fact.would_replace ?? fact.disagrees_with[0];
  const decided = items.flatMap((one) => marks[one.fact.handle] ?? []);

  const show = (index: number) => {
    const next = items[index];
    if (!next) return;
    setEditing(false);
    setCurrent(next.fact.handle);
  };

  const decide = (decision: Decision) => {
    const next = { ...marks, [fact.handle]: decision };
    setMarks(next);
    setEditing(false);
    // On to the next one that is open. After the last one, back to those that were skipped.
    const open = [...items.slice(at + 1), ...items.slice(0, at)].find(
      (one) => !next[one.fact.handle],
    );
    if (open) setCurrent(open.fact.handle);
  };

  const undo = () =>
    setMarks((all) =>
      Object.fromEntries(Object.entries(all).filter(([one]) => one !== fact.handle)),
    );

  const approve = (replaces?: string) =>
    decide({ decision: "approve", fact: fact.handle, ...(replaces && { replaces }) });

  const actions: Action[] = lookOnly
    ? []
    : [
        {
          key: "a",
          label: ends ? `Approve, end ${ends.handle}` : "Approve",
          act: () => approve(ends?.handle),
        },
        ...(ends ? [{ key: "b", label: "Approve, both are true", act: () => approve() }] : []),
        {
          key: "r",
          label: "Reject",
          act: () => decide({ decision: "reject", fact: fact.handle }),
          wrong: true,
        },
        { key: "e", label: "Edit", act: () => setEditing(true) },
        ...(mark ? [{ key: "u", label: "Undo", act: undo }] : []),
      ];
  const signAll = () => {
    if (decided.length > 0) sign(decided);
  };

  const onKeyDown = (event: KeyboardEvent) => {
    const typing = (event.target as HTMLElement).closest("input");
    if (typing || event.ctrlKey || event.metaKey || event.altKey) return;
    const key = event.key.toLowerCase();
    if (key === "j" || key === "arrowright") show(at + 1);
    else if (key === "k" || key === "arrowleft") show(at - 1);
    else if (key === "s") signAll();
    else {
      const action = actions.find((one) => one.key === key);
      if (!action) return;
      action.act();
    }
    event.preventDefault();
  };

  return (
    <>
      <div
        ref={region}
        role="group"
        aria-labelledby="inbox"
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="mt-6 outline-none"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p>
            {lookOnly
              ? `${items.length} ${items.length === 1 ? "fact" : "facts"} to decide on. `
              : `${decided.length} of ${items.length} decided. `}
            {lookOnly || (
              <span className="text-faded pointer-coarse:hidden">
                Move with <Key>J</Key> and <Key>K</Key>.
              </span>
            )}
          </p>
          {!lookOnly && (
            <button
              type="button"
              aria-disabled={decided.length === 0}
              onClick={signAll}
              className={BUTTON.main}
            >
              {decided.length === 0 && "Sign"}
              {decided.length === 1 && "Sign 1 decision"}
              {decided.length > 1 && `Sign ${decided.length} decisions`}
              <Key>S</Key>
            </button>
          )}
        </div>
        <p role="status" className="sr-only">
          Fact {at + 1} of {items.length}: {fact.statement} <Mark decision={mark} />
        </p>
        <div className="mt-4 grid items-start gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,5fr)]">
          <article className="flex flex-col border border-rule lg:sticky lg:top-4 lg:order-last lg:min-h-[30rem]">
            <div className="grow p-4 sm:p-6">
              <p className="text-faded">
                <Whence item={item} />
              </p>
              {editing ? (
                <Edit
                  fact={fact}
                  ends={ends?.handle}
                  onSave={decide}
                  onCancel={() => setEditing(false)}
                />
              ) : (
                <>
                  <h2 className="mt-3 text-2xl leading-snug break-words">
                    <Statement fact={fact} />
                  </h2>
                  <Line fact={fact} />
                </>
              )}
              <div className={`mt-6 grid gap-8 ${item.against.length > 0 ? "md:grid-cols-2" : ""}`}>
                <Rests title="It rests on" fact={fact} />
                {item.against.map((other) => (
                  <Rests key={other.handle} title={relation(fact, other)} fact={other} named />
                ))}
              </div>
            </div>
            {actions.length > 0 && (
              <div className="sticky bottom-0 flex flex-wrap gap-2 border-t border-rule bg-bar p-3">
                {actions.map(({ key, label, act, wrong }) => (
                  <button
                    key={key}
                    type="button"
                    onClick={act}
                    className={wrong ? BUTTON.wrong : BUTTON.plain}
                  >
                    {label}
                    <Key>{key.toUpperCase()}</Key>
                  </button>
                ))}
              </div>
            )}
          </article>
          <ol
            aria-label="Facts that wait"
            className="border-t border-rule lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto"
          >
            {items.map(({ fact: { handle, statement } }, index) => (
              <li
                key={handle}
                ref={index === at ? scrollHere : undefined}
                className="border-b border-rule odd:bg-bar"
              >
                <button
                  type="button"
                  aria-current={index === at}
                  onClick={() => show(index)}
                  className="flex min-h-11 w-full cursor-pointer items-baseline justify-between gap-3 border-l-4 border-transparent px-3 py-2 text-left aria-current:border-stamp"
                >
                  <span className="line-clamp-2 min-w-0 break-words">{statement}</span>
                  <Mark decision={marks[handle]} />
                </button>
              </li>
            ))}
          </ol>
        </div>
      </div>
      {window}
    </>
  );
}

type Action = { key: string; label: string; act: () => void; wrong?: boolean };

/** Keep the current fact in sight where the list scrolls by itself, and leave the page alone. */
function scrollHere(row: HTMLElement | null) {
  const list = row?.parentElement;
  if (!row || !list || list.scrollHeight <= list.clientHeight) return;
  const above = row.offsetTop - list.offsetTop;
  if (above < list.scrollTop) list.scrollTop = above;
  const below = above + row.offsetHeight - list.clientHeight;
  if (below > list.scrollTop) list.scrollTop = below;
}

/** What was decided about a fact, in the margin of the list. */
function Mark({ decision }: { decision?: Decision }) {
  if (!decision) return null;
  return (
    <span className="shrink-0 font-mono text-sm text-stamp">
      {decision.decision === "correct" ? "edited" : decision.decision}
    </span>
  );
}

/** A key that does the same as the button. Nobody needs to see it on a phone. */
const Key = ({ children }: { children: string }) => (
  <kbd className="font-mono text-sm font-normal opacity-70 pointer-coarse:hidden">{children}</kbd>
);

function Whence({ item: { kind, fact } }: { item: InboxItem }) {
  if (kind === "contradiction") return "This counts as true, and so does something it contradicts.";
  if (fact.trust !== "waiting") return "You can decide again. The new decision counts.";
  if (kind === "imported") return `A model read this in ${fact.scope}.`;
  // Only a token has a name that somebody has signed for.
  const who =
    fact.proposed_by ??
    (fact.proposed_with ? `A program that calls itself ${fact.proposed_with}` : "An agent");
  return (
    <>
      {who} proposed this on <When at={fact.recorded_at} day />.
    </>
  );
}

const Line = ({ fact }: { fact: FactView }) => (
  <p className="mt-2 font-mono text-sm text-faded">
    <Link href={`/source/${fact.handle}`} className={LINK}>
      {fact.handle}
    </Link>{" "}
    {fact.when}
  </p>
);

function relation(fact: FactView, other: FactView) {
  if (fact.would_replace?.handle === other.handle) return "It would replace";
  const contradicts = fact.disagrees_with.some(({ handle }) => handle === other.handle);
  return contradicts ? "It contradicts" : "It sounds like";
}

function Rests({ title, fact, named }: { title: string; fact: FactView; named?: boolean }) {
  return (
    <section className="min-w-0">
      <h3 className="font-medium">{title}</h3>
      {named && (
        <>
          <p className="mt-2 break-words">
            <Statement fact={fact} />
          </p>
          <Line fact={fact} />
        </>
      )}
      <div className="mt-3 grid gap-4">
        {fact.quotes.map((quote) => (
          <Quote key={`${quote.path} ${quote.first_line} ${quote.written_on}`} quote={quote} />
        ))}
      </div>
    </section>
  );
}
