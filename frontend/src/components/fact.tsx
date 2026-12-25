import Link from "next/link";
import type { FactView, QuoteView } from "@/lib/schema";
import { When } from "./when";

export const LINK = "text-stamp underline underline-offset-4";

/** The sentence that people sign, with the two things in it easier to see than what joins them. */
export function Statement({ fact }: { fact: Pick<FactView, "statement" | "predicate"> }) {
  const [subject, ...rest] = fact.statement.split(` ${fact.predicate} `);
  if (rest.length !== 1) return fact.statement;
  return (
    <>
      <span className="font-semibold">{subject}</span> {fact.predicate}{" "}
      <span className="font-semibold">{rest[0]}</span>
    </>
  );
}

/** The words a fact rests on, with their lines in the document. */
export function Quote({ quote }: { quote: QuoteView }) {
  const { first_line: first, last_line: last } = quote;
  const lines = first === last ? `line ${first}` : `lines ${first} to ${last}`;
  return (
    <figure className="border-l-4 border-rule pl-4">
      <blockquote className="font-mono text-[0.8125rem] leading-6 break-words whitespace-pre-wrap">
        {quote.text}
      </blockquote>
      <figcaption className="mt-1 break-words text-faded">
        {quote.origin === "agent" ? (
          <span className="text-red">Only the agent says this. No document holds these words.</span>
        ) : (
          <>
            {quote.passage ? (
              <Link
                href={`/source/${quote.passage}?lines=${first}-${last}#line-${first}`}
                className={LINK}
              >
                {quote.path}, {lines}
              </Link>
            ) : (
              `${quote.path}, ${lines}`
            )}{" "}
            in {quote.scope}
            {quote.written_on && `, written ${quote.written_on}`}
            {!quote.current && <span className="text-red">. The document has changed since.</span>}
          </>
        )}
      </figcaption>
    </figure>
  );
}

const RULES: Record<string, string> = {
  "owner-file": "A model read this in a folder of an owner. Nobody has reviewed it.",
  "same-fact": "Left out, because another fact says the same.",
  outdated: "Left out, because it was out of date already when it was found.",
};

/** Who says that a fact is true, in one sentence. */
export function Trust({ fact }: { fact: FactView }) {
  if (fact.trust === "waiting") return "Waits for a person.";
  if (fact.trust === "gone")
    return "This does not count any more. No document says it, and nobody has approved it.";
  const rule = fact.decided_by && RULES[fact.decided_by];
  if (rule) return rule;
  return (
    <>
      {fact.trust === "rejected" ? "Rejected" : "Approved"} by {fact.decided_by}
      {fact.decided_at && (
        <>
          {" "}
          on <When at={fact.decided_at} day />
        </>
      )}
      .
    </>
  );
}
