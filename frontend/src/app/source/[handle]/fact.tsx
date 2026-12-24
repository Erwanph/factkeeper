import { createHash } from "node:crypto";
import Link from "next/link";
import type { ReactNode } from "react";
import { LINK, Quote, Statement, Trust } from "@/components/fact";
import { When } from "@/components/when";
import { getSignature } from "@/lib/api";
import type { FactView, Mention } from "@/lib/schema";

/** A fact, the words it rests on, what came before and after it, and who signed for it. */
export function Fact({ fact }: { fact: FactView }) {
  const signed = fact.signature !== null;
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="min-w-0 flex-1 basis-80">
          <h1 className="text-2xl leading-snug break-words sm:text-3xl">
            <Statement fact={fact} />
          </h1>
          <p className="mt-2 font-mono text-sm text-faded">
            {fact.handle} {fact.when}
          </p>
        </div>
        {signed && <Stamp fact={fact} />}
      </div>
      <p className="mt-4">
        <Trust fact={fact} />{" "}
        <Link href={`/inbox?fact=${fact.handle}`} className={LINK}>
          {signed ? "Decide again" : "Decide"}
        </Link>
      </p>
      <Part title="Where it comes from">
        <div className="grid gap-5">
          {fact.quotes.map((quote) => (
            <Quote key={`${quote.path} ${quote.first_line} ${quote.written_on}`} quote={quote} />
          ))}
        </div>
      </Part>
      {(fact.replaced.length > 0 || fact.replaced_by) && (
        <Part title="Over time">
          <ol className="border-t border-rule">
            {fact.replaced.toReversed().map((one) => (
              <Entry key={one.handle} mention={one} />
            ))}
            <Entry mention={fact} here />
            {fact.replaced_by && <Entry mention={fact.replaced_by} />}
          </ol>
        </Part>
      )}
      {fact.disagrees_with.length > 0 && (
        <Part title="What says otherwise">
          <ul className="border-t border-rule">
            {fact.disagrees_with.map((one) => (
              <Entry key={one.handle} mention={one} />
            ))}
          </ul>
        </Part>
      )}
      {fact.signature !== null && <Signed id={fact.signature} />}
    </>
  );
}

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="mt-10">
    <h2 className="mb-3 text-lg font-medium">{title}</h2>
    {children}
  </section>
);

/** Only a person leaves one of these. */
function Stamp({ fact }: { fact: FactView }) {
  const rejected = fact.trust === "rejected";
  return (
    <p
      className={`shrink-0 -rotate-3 border-2 px-3 py-1.5 text-center font-mono text-sm leading-5 outline-1 outline-offset-2 ${rejected ? "text-red" : "text-stamp"}`}
    >
      <span className="block text-base font-semibold tracking-widest uppercase">
        {rejected ? "Rejected" : "Approved"}
      </span>
      {fact.decided_by}
      <br />
      {fact.decided_at && <When at={fact.decided_at} day />}
    </p>
  );
}

function Entry({ mention, here }: { mention: Mention; here?: boolean }) {
  return (
    <li className="flex flex-wrap gap-x-4 border-b border-rule px-3 py-2 odd:bg-bar">
      <span className="w-48 shrink-0 font-mono text-sm leading-6 text-faded">{mention.when}</span>
      <span className="min-w-0 flex-1 basis-60 break-words">
        {here ? (
          <span className="font-medium">{mention.statement}</span>
        ) : (
          <Link href={`/source/${mention.handle}`} className={LINK}>
            {mention.statement}
          </Link>
        )}
      </span>
    </li>
  );
}

async function Signed({ id }: { id: number }) {
  const found = await getSignature(id);
  if (!found.ok || !found.value) return null;
  const { document, public_key, signed_at } = found.value;
  const key = createHash("sha256").update(Buffer.from(public_key, "base64url")).digest("hex");
  return (
    <Part title="The signature">
      <p>
        Signed on <When at={signed_at} /> with the passkey{" "}
        <span className="font-mono whitespace-nowrap">
          {key.slice(0, 16).match(/.{4}/g)?.join(" ")}
        </span>
        . To check it on your own computer, run{" "}
        <code className="font-mono text-[0.9em]">factkeeper verify</code>.
      </p>
      <details className="mt-3">
        <summary className="cursor-pointer text-faded">The text that was signed</summary>
        <pre className="mt-2 max-h-96 overflow-auto border-y border-rule bg-bar px-4 py-3 font-mono text-xs leading-5 whitespace-pre-wrap">
          {document}
        </pre>
      </details>
    </Part>
  );
}
