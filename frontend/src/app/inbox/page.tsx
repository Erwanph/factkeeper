import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { type ReactNode, Suspense } from "react";
import { LINK } from "@/components/fact";
import { Problem } from "@/components/problem";
import { getInbox, getMe, getWelcome } from "@/lib/api";
import { Folders } from "./folders";
import { Review } from "./review";

export const metadata: Metadata = { title: "Inbox" };

export default function Page({ searchParams }: PageProps<"/inbox">) {
  return (
    <>
      <h1 id="inbox" className="text-2xl font-semibold">
        Inbox
      </h1>
      <Suspense fallback={<div aria-busy="true" className="mt-6 h-96 bg-bar" />}>
        <Waiting searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Waiting({ searchParams }: Pick<PageProps<"/inbox">, "searchParams">) {
  const { fact } = await searchParams;
  const only = typeof fact === "string" ? fact : undefined;
  const [me, welcome, inbox] = await Promise.all([getMe(), getWelcome(), getInbox(only)]);
  const signIn = `/sign-in?next=${encodeURIComponent(only ? `/inbox?fact=${only}` : "/inbox")}`;
  // Whoever may search without an account may look here too. Nothing is here before there is an owner.
  const nobodyYet = welcome.ok && !welcome.value.has_owner;
  if (!me && (nobodyYet || (!inbox.ok && inbox.status === 401))) redirect(signIn);
  if (!inbox.ok) {
    return (
      <div className="mt-6">
        <Problem result={inbox} />
      </div>
    );
  }
  const { items, folders, waiting } = inbox.value;
  const [first, ...others] = items;
  const all = Object.values(waiting).reduce((sum, count) => sum + count, 0);
  const lookOnly = me ? (
    me.role === "reader" && "As a reader you can look, but not decide."
  ) : (
    <>
      You can look around.{" "}
      <Link href={signIn} className={LINK}>
        Sign in
      </Link>{" "}
      to decide.
    </>
  );
  return (
    <>
      {!only && <Folders folders={folders} role={me?.role} />}
      {first ? (
        <Review key={only} items={[first, ...others]} lookOnly={lookOnly} />
      ) : (
        <Nothing lookOnly={lookOnly} />
      )}
      {!only && all > items.length && (
        <p className="mt-6 text-faded">
          {all - items.length} more wait. They show up when these are decided.
        </p>
      )}
    </>
  );
}

function Nothing({ lookOnly }: { lookOnly: ReactNode }) {
  return (
    <div className="mt-6 max-w-prose">
      <p className="text-lg">
        {lookOnly ? "Nothing waits at the moment." : "Nothing waits for you."}
      </p>
      {lookOnly && <p className="mt-2">{lookOnly}</p>}
      <p className="mt-2 text-faded">
        When an agent proposes a fact, it lands here with the words it rests on. No agent reads it
        as true before you approve it.{" "}
        <Link href="/connect" className={LINK}>
          Connect an agent
        </Link>
      </p>
    </div>
  );
}
