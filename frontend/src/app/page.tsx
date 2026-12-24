import Link from "next/link";
import { Suspense } from "react";
import { Problem } from "@/components/problem";
import { type Answer, getScopes, type Item, recall } from "@/lib/api";
import { Ask } from "./ask";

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

async function Recall({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const asked = await searchParams;
  const question = one(asked.q)?.trim() ?? "";
  const scope = one(asked.scope) ?? "";
  const budget = Math.min(8000, Math.max(100, Number(one(asked.budget)) || 800));

  const scopes = await getScopes();
  if (!scopes.ok) return <Problem result={scopes} />;
  if (scopes.value.length === 0) return <Empty />;
  return (
    <>
      <Ask
        key={`${question}|${budget}|${scope}`}
        question={question}
        budget={budget}
        scope={scope}
        scopes={scopes.value.map(({ name }) => name)}
      />
      <div className="mt-10">
        {question ? <Found question={question} budget={budget} scope={scope} /> : <Hint />}
      </div>
    </>
  );
}

async function Found(asked: { question: string; budget: number; scope: string }) {
  const result = await recall(asked.question, asked.budget, asked.scope);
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

function Summary({ answer }: { answer: Answer }) {
  const passages = `${answer.items.length} ${answer.items.length === 1 ? "passage" : "passages"}`;
  return (
    <div role="status">
      <p className="text-lg">
        {answer.found ? passages : "Nothing relevant found"}, {answer.tokens} of {answer.budget}{" "}
        tokens, {answer.ms} ms
      </p>
      <div aria-hidden className="mt-2 h-1.5 bg-bar">
        <div
          className="h-full bg-stamp"
          style={{ width: `${Math.min(100, (answer.tokens / answer.budget) * 100)}%` }}
        />
      </div>
      {answer.left_out > 0 && (
        <p className="mt-2 text-faded">
          {answer.left_out} more matched but did not fit into the budget.
        </p>
      )}
    </div>
  );
}

function Source({ item }: { item: Item }) {
  return (
    <li className="border-b border-rule px-3 py-3 odd:bg-bar">
      <Link
        href={`/source/${item.handle}`}
        className="font-mono text-stamp underline underline-offset-4"
      >
        {item.handle}
      </Link>{" "}
      <span className="break-words">
        {item.scope}: {item.path}
      </span>
      {item.heading && <p className="mt-1 text-faded">{item.heading}</p>}
      <p className="mt-1 font-mono text-sm text-faded">
        meaning {item.similarity.toFixed(2)} · words {item.words.toFixed(2)} · {item.tokens} tokens
        {item.written_on && ` · ${item.written_on}`}
      </p>
    </li>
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
