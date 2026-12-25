import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { BUTTON } from "@/components/button";
import { LINK } from "@/components/fact";
import { Problem } from "@/components/problem";
import { Readers } from "@/components/readers";
import { When } from "@/components/when";
import { getActivity, getMe } from "@/lib/api";
import type { Event, Models } from "@/lib/schema";
import { Days } from "./days";

export const metadata: Metadata = { title: "Activity" };

const KINDS = [
  [undefined, "Everything"],
  ["recall", "Questions"],
  ["change", "Changes"],
  ["model", "Language model"],
] as const;

export default function Page({ searchParams }: PageProps<"/activity">) {
  return (
    <>
      <h1 className="text-2xl font-semibold">Activity</h1>
      <Suspense fallback={<div aria-busy="true" className="mt-6 h-96 bg-bar" />}>
        <Loaded searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Loaded({ searchParams }: Pick<PageProps<"/activity">, "searchParams">) {
  const asked = await searchParams;
  const kind = KINDS.find(([one]) => one && one === asked.kind)?.[0];
  const before = typeof asked.before === "string" ? asked.before : undefined;
  if (!(await getMe())) redirect("/sign-in?next=/activity");
  const activity = await getActivity(kind, before);
  if (!activity.ok) {
    return (
      <div className="mt-6">
        <Problem result={activity} />
      </div>
    );
  }
  const { events, readers, days, models } = activity.value;
  const oldest = events.at(-1)?.at;
  return (
    <>
      <section aria-label="Questions by day" className="mt-6">
        <Days days={days} />
      </section>

      <section aria-labelledby="readers" className="mt-10">
        <h2 id="readers" className="text-xl font-semibold">
          Who asked
        </h2>
        <p className="mt-2 max-w-prose text-faded">
          In the last 30 days. A program chooses its own name, so only the name of a token is proof.
        </p>
        <Readers readers={readers} />
      </section>

      <section aria-labelledby="models" className="mt-10">
        <h2 id="models" className="text-xl font-semibold">
          Language model
        </h2>
        <Cost models={models} />
      </section>

      <section aria-labelledby="log" className="mt-10">
        <h2 id="log" className="text-xl font-semibold">
          Log
        </h2>
        <nav aria-label="Show" className="mt-3 flex flex-wrap gap-x-5">
          {KINDS.map(([one, name]) => (
            <Link
              key={name}
              href={one ? `/activity?kind=${one}` : "/activity"}
              scroll={false}
              aria-current={one === kind ? "true" : undefined}
              className="flex min-h-11 items-center border-b-2 border-transparent text-faded hover:text-ink aria-[current=true]:border-stamp aria-[current=true]:font-medium aria-[current=true]:text-ink"
            >
              {name}
            </Link>
          ))}
        </nav>
        <ul className="border-t border-rule">
          {events.map((event, index) => (
            <Row key={index} event={event} />
          ))}
          {events.length === 0 && <li className="bg-bar px-3 py-3">Nothing has happened yet.</li>}
        </ul>
        {oldest && events.length === 50 && (
          <Link
            href={`/activity?${new URLSearchParams({ ...(kind && { kind }), before: oldest })}`}
            className={`${BUTTON.plain} mt-6`}
          >
            Older
          </Link>
        )}
      </section>
    </>
  );
}

const usd = (amount: string) => `$${Number(amount).toFixed(Number(amount) < 1 ? 4 : 2)}`;

function Cost({ models }: { models: Models }) {
  if (models.calls === 0) {
    return (
      <p className="mt-2 max-w-prose text-faded">
        No calls in the last 30 days. Recall works without a language model. One is only used to
        read facts out of documents.
      </p>
    );
  }
  const tokens = (count: number) => count.toLocaleString("en");
  return (
    <p className="mt-2 max-w-prose">
      {tokens(models.calls)} calls in the last 30 days, with {tokens(models.input_tokens)} tokens in
      and {tokens(models.output_tokens)} out. The provider billed {usd(models.billed_usd)}. At the
      list price of the paid model it would be {usd(models.list_price_usd)}.
    </p>
  );
}

function Row({ event }: { event: Event }) {
  const { at, kind, who, tokens, detail } = event;
  return (
    <li className="grid gap-x-6 gap-y-1 border-b border-rule px-3 py-2 odd:bg-bar md:grid-cols-[9.5rem_minmax(0,1fr)_auto]">
      <span className="font-mono text-sm leading-6 text-faded">
        <When at={at} />
      </span>
      <span className="min-w-0 break-words">
        <span className="font-medium">{who}</span> <What event={event} />
      </span>
      <span className="font-mono text-sm leading-6 text-faded">
        {[
          kind === "recall" && `found ${detail.found ?? 0}`,
          tokens !== null && `${tokens.toLocaleString("en")} tokens`,
          kind === "model" && detail.outcome !== "ok" && String(detail.outcome),
        ]
          .filter(Boolean)
          .join(", ")}
      </span>
    </li>
  );
}

const DID: Record<string, string> = {
  approve: "approved",
  reject: "rejected",
  correct: "corrected",
  propose: "proposed",
  vouch: "vouched for the folder",
  disown: "took back their word for the folder",
  invite: "invited",
  add_device: "allowed another device for",
  create_token: "created the token",
  let_in: "let in",
  sync: "read the folder",
  record: "recorded facts from",
  revoke: "revoked",
  sign_in: "signed in with",
  "passkey.add": "added the passkey",
  extract: "read facts for",
};

function What({ event: { kind, action, subject, detail } }: { event: Event }) {
  if (kind === "recall") {
    const where = [
      detail.scope && `in ${detail.scope}`,
      detail.as_of && `as of ${detail.as_of}`,
    ].filter(Boolean);
    return (
      <>
        asked “{subject}”
        {where.length > 0 && <span className="text-faded"> {where.join(", ")}</span>}
      </>
    );
  }
  const signature = typeof detail.signature === "number" && detail.signature;
  const counts = ["changed", "gone", "facts"]
    .filter((what) => detail[what])
    .map((what) => `${detail[what]} ${what}`)
    .join(", ");
  return (
    <>
      {DID[action] ?? action}{" "}
      {/^F\d+$/.test(subject) ? (
        <Link href={`/source/${subject}`} className={LINK}>
          {subject}
        </Link>
      ) : (
        subject
      )}
      {counts && <span className="text-faded">, {counts}</span>}
      {signature && <span className="text-faded">, signature {signature}</span>}
    </>
  );
}
