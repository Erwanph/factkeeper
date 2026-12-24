import type { Metadata } from "next";
import Form from "next/form";
import { Suspense } from "react";
import { FIELD } from "@/components/button";
import { Problem } from "@/components/problem";
import { getGraph, getScopes } from "@/lib/api";
import { Picture } from "./picture";
import { Scopes } from "./scopes";

export const metadata: Metadata = { title: "Graph" };

export default function Page({ searchParams }: PageProps<"/graph">) {
  return (
    <>
      <h1 className="text-2xl font-semibold">Graph</h1>
      <Suspense fallback={<div aria-busy="true" className="mt-6 h-[36rem] bg-bar" />}>
        <Loaded searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Loaded({ searchParams }: Pick<PageProps<"/graph">, "searchParams">) {
  const { scope } = await searchParams;
  const only = typeof scope === "string" ? scope : "";
  const [scopes, graph] = await Promise.all([getScopes(), getGraph(only)]);
  const failed = !scopes.ok ? scopes : !graph.ok ? graph : null;
  if (failed || !scopes.ok || !graph.ok) {
    return <div className="mt-6">{failed && <Problem result={failed} />}</div>;
  }
  const { links, left_out: leftOut } = graph.value;
  return (
    <>
      <Form action="/graph" className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3">
        <Scopes names={scopes.value.map(({ name }) => name)} chosen={only} className={FIELD} />
      </Form>
      {links.length === 0 ? (
        <Empty />
      ) : (
        <Picture key={only} graph={graph.value} today={new Date().toISOString().slice(0, 10)} />
      )}
      {leftOut > 0 && (
        <p className="mt-6 text-faded">
          {leftOut} older facts are left out, because nobody could read a picture with all of them.
          Choose a scope to see fewer.
        </p>
      )}
    </>
  );
}

function Empty() {
  return (
    <div className="mt-8 max-w-prose">
      <p className="text-xl font-medium">There are no facts here yet</p>
      <p className="mt-2">
        A fact appears when a person approves one, or when a model reads the documents of a folder
        that somebody has vouched for.
      </p>
      <pre className="mt-4 overflow-x-auto border-y border-rule bg-bar px-4 py-3 font-mono text-sm">
        factkeeper extract NAME
      </pre>
    </div>
  );
}
