import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { LINK } from "@/components/fact";
import { Problem } from "@/components/problem";
import { Readers } from "@/components/readers";
import { getActivity, getMe, getWelcome } from "@/lib/api";
import { LookAgain } from "./look-again";
import { Setup } from "./setup";

export const metadata: Metadata = { title: "Connect" };

export default function Page() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Connect an agent</h1>
      <p className="mt-2 max-w-prose text-faded">
        An agent reaches the memory over MCP. It can search, read sources and propose facts. It has
        no way to approve one.
      </p>
      <Suspense fallback={<div aria-busy="true" className="mt-6 h-96 bg-bar" />}>
        <Ways />
      </Suspense>
      <section aria-labelledby="seen" className="mt-12">
        <h2 id="seen" className="text-xl font-semibold">
          Did it work?
        </h2>
        <p className="mt-2 max-w-prose text-faded">
          Ask your agent something that your documents answer. It appears here within seconds.
        </p>
        <Suspense fallback={<div aria-busy="true" className="mt-4 h-24 bg-bar" />}>
          <Seen />
        </Suspense>
      </section>
    </>
  );
}

async function Ways() {
  const [welcome, me] = await Promise.all([getWelcome(), getMe()]);
  if (!welcome.ok) {
    return (
      <div className="mt-6">
        <Problem result={welcome} />
      </div>
    );
  }
  const { api, open_scopes: open, issuer } = welcome.value;
  return <Setup url={`${api}/mcp`} api={api} open={open} issuer={issuer} role={me?.role} />;
}

async function Seen() {
  if (!(await getMe())) {
    return (
      <p className="mt-4">
        <Link href="/sign-in?next=/connect" className={LINK}>
          Sign in
        </Link>{" "}
        to see which agents have asked.
      </p>
    );
  }
  const activity = await getActivity("recall");
  if (!activity.ok) return <Problem result={activity} />;
  return (
    <>
      <Readers readers={activity.value.readers} />
      <LookAgain />
    </>
  );
}
