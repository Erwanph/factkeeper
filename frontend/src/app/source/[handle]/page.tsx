import type { Metadata } from "next";
import { Suspense } from "react";
import { Problem } from "@/components/problem";
import { openSource } from "@/lib/api";

export const metadata: Metadata = { title: "Source" };

export default function Page({ params }: PageProps<"/source/[handle]">) {
  return (
    <Suspense fallback={<div aria-busy="true" className="h-64 bg-bar" />}>
      <Source params={params} />
    </Suspense>
  );
}

async function Source({ params }: Pick<PageProps<"/source/[handle]">, "params">) {
  const { handle } = await params;
  const result = await openSource(handle, 3000);
  if (!result.ok) {
    return (
      <>
        <h1 className="mb-6 text-2xl font-semibold">Source</h1>
        <Problem result={result} />
      </>
    );
  }
  const opened = result.value;
  // The first line repeats what the heading of this page says.
  const body = opened.text.slice(opened.text.indexOf("\n") + 1);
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
      <pre className="mt-6 border-y border-rule bg-bar px-4 py-3 font-mono text-[0.8125rem] leading-6 break-words whitespace-pre-wrap">
        {body}
      </pre>
    </>
  );
}
