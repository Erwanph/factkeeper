import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { BUTTON } from "@/components/button";
import { Problem } from "@/components/problem";
import { signOut } from "@/lib/actions";
import { getAccess, getMe, getScopes } from "@/lib/api";
import { Lists } from "./lists";

export const metadata: Metadata = { title: "Access" };

export default function Page() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Access</h1>
      <Suspense fallback={<div aria-busy="true" className="mt-6 h-96 bg-bar" />}>
        <Loaded />
      </Suspense>
    </>
  );
}

async function Loaded() {
  const me = await getMe();
  if (!me) redirect("/sign-in?next=/access");
  const [access, scopes] = await Promise.all([getAccess(), getScopes()]);
  const failed = !access.ok ? access : !scopes.ok ? scopes : null;
  return (
    <>
      <form action={signOut} className="mt-2 flex flex-wrap items-center gap-x-6 gap-y-2">
        <p className="text-faded">
          You are {me.name}, {me.role}.
        </p>
        <button type="submit" className={BUTTON.plain}>
          Sign out
        </button>
      </form>
      {failed && (
        <div className="mt-6">
          <Problem result={failed} />
        </div>
      )}
      {access.ok && scopes.ok && <Lists access={access.value} folders={scopes.value} me={me} />}
    </>
  );
}
