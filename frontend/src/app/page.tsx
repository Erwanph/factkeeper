import Link from "next/link";
import { Suspense } from "react";
import { LINK, Statement, Trust } from "@/components/fact";
import { Problem } from "@/components/problem";
import { getScopes, recall } from "@/lib/api";
import type { Answer, Item } from "@/lib/schema";
import { Ask } from "./ask";
import { Examples, Welcome } from "./demo";

export default function Page({ searchParams }: PageProps<"/">) {
  return (
    <>
      <h1 className="sr-only">Recall</h1>
      <Suspense fallback={<div aria-busy="true" className="h-40 bg-bar" />}>
        <Recall searchParams={searchParams} />
      </Suspense>
    </>
  );
}

const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

export type Asked = { question: string; budget: number; scope: string; day: string };

async function Recall({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  const asked: Asked = {
    question: one(params.q)?.trim() ?? "",
    scope: one(params.scope) ?? "",
    budget: Math.min(8000, Math.max(100, Number(one(params.budget)) || 800)),
    day: one(params.day)?.match(/^\d{4}-\d\d-\d\d$/)?.[0] ?? "",
  };

  const scopes = await getScopes();
  if (!scopes.ok) return <Problem result={scopes} />;
  if (scopes.value.length === 0) return <Empty />;
  const isDemo = Boolean(process.env.FACTKEEPER_DEMO);
  return (
    <>
      {isDemo && !asked.question && <Welcome />}
      <Ask
        key={JSON.stringify(asked)}
        asked={asked}
        scopes={scopes.value.map(({ name }) => name)}
      />
      <div className="mt-10">
        {asked.question ? <Found asked={asked} /> : isDemo ? <Examples /> : <Hint />}
      </div>
    </>
  );
}

async function Found({ asked: { question, budget, scope, day } }: { asked: Asked }) {
  const result = await recall({
    query: question,
    budget,
    scope: scope || null,
    as_of: day || null,
    using: "both",
  });
  if (!result.ok) return <Problem result={result} />;
  const answer = result.value;
  return (
    <>
      <Summary answer={answer} />
      <div className="mt-6 grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="text">
          <h2 id="text" className="font-medium">
            What the agent reads
          </h2>
          <pre className="mt-2 border-y border-rule bg-bar px-4 py-3 font-mono text-[0.8125rem] leading-6 break-words whitespace-pre-wrap">
            {answer.text}
          </pre>
        </section>
        {answer.found && (
          <section aria-labelledby="sources">
            <h2 id="sources" className="font-medium">
              Where it comes from
            </h2>
            <ol aria-labelledby="sources" className="mt-2 border-t border-rule">
              {answer.items.map((item) => (
                <Source key={item.handle} item={item} />
              ))}
            </ol>
          </section>
        )}
      </div>
    </>
  );
}

const count = (many: number, one: string) => `${many} ${one}${many === 1 ? "" : "s"}`;

function Summary({ answer }: { answer: Answer }) {
  const facts = answer.items.filter((item) => item.fact).length;
  const passages = answer.items.length - facts;
  const found = [facts && count(facts, "fact"), passages && count(passages, "passage")];
  return (
    <div role="status">
      <p className="text-lg">
        {answer.found ? found.filter(Boolean).join(" and ") : "Nothing relevant found"},{" "}
        {answer.tokens} of {answer.budget} tokens, {answer.ms} ms
      </p>
      <Meter share={answer.tokens / answer.budget} className="mt-2 h-1.5" />
      {answer.left_out > 0 && (
        <p className="mt-2 text-faded">
          {answer.left_out} more matched but did not fit into the budget.
        </p>
      )}
    </div>
  );
}

const Meter = ({ share, className }: { share: number; className: string }) => (
  <span aria-hidden className={`block bg-rule/50 ${className}`}>
    <span
      className="block h-full bg-stamp"
      style={{ width: `${Math.min(100, Math.max(0, share * 100))}%` }}
    />
  </span>
);

function Source({ item }: { item: Item }) {
  const { fact } = item;
  return (
    <li className="border-b border-rule px-3 py-3 odd:bg-bar">
      <Link href={`/source/${item.handle}`} className={`font-mono ${LINK}`}>
        {item.handle}
      </Link>{" "}
      <span className="break-words">
        {fact ? <Statement fact={fact} /> : `${item.scope}: ${item.path}`}
      </span>
      <p className="mt-1 text-faded">{fact ? <Trust fact={fact} /> : item.heading}</p>
      <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono text-sm text-faded">
        <Path name="meaning" value={item.similarity.toFixed(2)} share={item.similarity} />
        <Path name="words" value={item.words.toFixed(2)} share={item.words} />
        {item.hops > 0 && <Path name="graph" value={count(item.hops, "step")} />}
        <Path name="tokens" value={String(item.tokens)} />
        {(fact || item.written_on) && (
          <Path name="date" value={fact?.when ?? item.written_on ?? ""} />
        )}
      </dl>
    </li>
  );
}

/** One way in which something was found, and how strongly. */
function Path({ name, value, share }: { name: string; value: string; share?: number }) {
  return (
    <div className="flex items-center gap-2">
      <dt>{name}</dt>
      <dd className="flex items-center gap-2 text-ink">
        {value}
        {share !== undefined && <Meter share={share} className="h-1 w-8" />}
      </dd>
    </div>
  );
}

function Hint() {
  return (
    <p className="max-w-prose text-faded">
      You see exactly what an agent would get for the same question: the text, how many tokens it
      costs, and where each part comes from.
    </p>
  );
}

function Empty() {
  return (
    <div className="max-w-prose">
      <p className="text-2xl font-semibold">Nothing is stored yet</p>
      <p className="mt-3">
        Give Factkeeper a folder with documents. It reads Markdown and plain text, follows{" "}
        <code className="font-mono text-[0.9em]">.gitignore</code> and refuses files that hold a
        secret.
      </p>
      <pre className="mt-4 overflow-x-auto border-y border-rule bg-bar px-4 py-3 font-mono text-sm">
        factkeeper add path/to/your/project
      </pre>
    </div>
  );
}
