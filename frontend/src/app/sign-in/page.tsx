import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { Join, SignIn } from "@/components/passkey-button";
import { Problem } from "@/components/problem";
import { getMe, getWelcome } from "@/lib/api";

export const metadata: Metadata = { title: "Sign in" };

export default function Page({ searchParams }: PageProps<"/sign-in">) {
  return (
    <Suspense fallback={<div aria-busy="true" className="h-48 bg-bar" />}>
      <Door searchParams={searchParams} />
    </Suspense>
  );
}

async function Door({ searchParams }: Pick<PageProps<"/sign-in">, "searchParams">) {
  const { next } = await searchParams;
  const target = typeof next === "string" ? next : "/inbox";
  const welcome = await getWelcome();
  if (!welcome.ok) {
    return (
      <>
        <h1 className="mb-6 text-2xl font-semibold">Sign in</h1>
        <Problem result={welcome} />
      </>
    );
  }
  const { origin, has_owner } = welcome.value;
  await goTo(origin, `/sign-in?next=${encodeURIComponent(target)}`);
  if (await getMe()) redirect("/access");
  return (
    <div className="max-w-prose">
      <h1 className="text-2xl font-semibold">
        {has_owner ? "Sign in" : "Nobody owns this memory yet"}
      </h1>
      <p className="mt-3">
        {has_owner
          ? "Your passkey shows who you are, and later it signs what you approve. There is no password."
          : "The first person to create a passkey here becomes its owner. The passkey stays on your device, and it signs every fact that you approve."}
      </p>
      {has_owner ? <SignIn next={target} /> : <Join code={null} />}
      {has_owner && (
        <p className="mt-8 text-faded">
          No passkey yet? An owner can invite you on their Access page.
        </p>
      )}
    </div>
  );
}

/** A passkey only works at the address it was made for, so 127.0.0.1 has to become localhost. */
async function goTo(origin: string, path: string) {
  const sent = await headers();
  const host = sent.get("x-forwarded-host") ?? sent.get("host");
  if (host !== new URL(origin).host) redirect(origin + path);
}
