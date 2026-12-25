import type { Opened } from "@/lib/schema";

/** A part of a document with its line numbers. The lines that a fact rests on stand out. */
export function Passage({
  opened,
  first = 0,
  last = 0,
}: {
  opened: Opened;
  first?: number;
  last?: number;
}) {
  // What the text begins with stands in the heading of this page already.
  const lines = opened.text.split("\n").slice(opened.current ? 1 : 2);
  return (
    <>
      <h1 className="text-2xl font-semibold break-words">{opened.path}</h1>
      <p className="mt-2 text-faded">
        {opened.scope}, lines {opened.first_line} to {opened.last_line}
        {opened.written_on && `, written ${opened.written_on}`}, around{" "}
        <span className="font-mono">{opened.handle}</span>
      </p>
      {!opened.current && (
        <p className="mt-3 font-medium text-red">The document has changed since this version.</p>
      )}
      <pre className="mt-6 border-y border-rule bg-bar py-3 font-mono text-[0.8125rem] leading-6 break-words whitespace-pre-wrap">
        {lines.map((line, index) => {
          const number = opened.first_line + index;
          const quoted = first <= number && number <= last;
          return (
            <span
              key={number}
              id={`line-${number}`}
              data-line={number}
              className={`block scroll-mt-24 border-l-4 pr-4 pl-14 -indent-12 before:mr-4 before:inline-block before:w-8 before:text-right before:indent-0 before:text-faded before:content-[attr(data-line)] ${quoted ? "border-stamp bg-rule/40" : "border-transparent"}`}
            >
              {line}
              {"\n"}
            </span>
          );
        })}
      </pre>
    </>
  );
}
