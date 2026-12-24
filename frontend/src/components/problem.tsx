import Link from "next/link";
import type { Result } from "@/lib/api";
import { WithCommands } from "./with-commands";

/** Say what went wrong and what to do about it. */
export function Problem({ result }: { result: Extract<Result<unknown>, { ok: false }> }) {
  const unreachable = result.status === null;
  return (
    <div role="alert" className="border-l-4 border-red bg-bar px-4 py-3">
      <p className="font-semibold text-red">
        {unreachable ? "The API is not answering" : result.reason}
      </p>
      <p className="mt-1 text-faded">
        {unreachable ? (
          <>
            {result.reason} The{" "}
            <Link href="/status" className="text-stamp underline underline-offset-4">
              status page
            </Link>{" "}
            shows what is missing.
          </>
        ) : (
          <WithCommands text={result.hint ?? "The log of the API says more."} />
        )}
      </p>
    </div>
  );
}
