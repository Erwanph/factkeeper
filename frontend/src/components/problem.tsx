import Link from "next/link";
import type { Failure } from "@/lib/api";
import { WithCommands } from "./with-commands";

const LINK = "text-stamp underline underline-offset-4";

/** Say what went wrong and what to do about it. */
export function Problem({ result }: { result: Failure }) {
  return (
    <div role="alert" className="border-l-4 border-red bg-bar px-4 py-3">
      <p className="font-semibold text-red">
        {result.status === null ? "The API is not answering" : result.reason}
      </p>
      <p className="mt-1 text-faded">
        <WhatToDo result={result} />
      </p>
    </div>
  );
}

function WhatToDo({ result }: { result: Failure }) {
  if (result.status === null) {
    return (
      <>
        {result.reason} The{" "}
        <Link href="/status" className={LINK}>
          status page
        </Link>{" "}
        shows what is missing.
      </>
    );
  }
  if (result.status === 401) {
    return (
      <Link href="/sign-in" className={LINK}>
        Sign in with a passkey
      </Link>
    );
  }
  return <WithCommands text={result.hint ?? "The log of the API says more."} />;
}
