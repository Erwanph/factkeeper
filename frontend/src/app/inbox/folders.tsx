"use client";

import { BUTTON } from "@/components/button";
import { useSigning } from "@/components/sign";
import type { Folder } from "@/lib/schema";

/** One decision about a folder settles everything that a model read in it. */
export function Folders({ folders, role }: { folders: Folder[]; role?: string }) {
  const { sign, window } = useSigning(() => {});
  if (folders.length === 0) return null;
  return (
    <>
      <ul className="mt-6 grid gap-3">
        {folders.map(({ scope, uri, waiting }) => (
          <li key={scope} className="flex flex-wrap items-center gap-x-6 gap-y-3 bg-bar px-4 py-3">
            <div className="min-w-0 flex-1 basis-72">
              <p>
                <span className="font-medium">Did you write {scope}?</span> {waiting}{" "}
                {waiting === 1 ? "fact waits" : "facts wait"} because nobody has said so.
              </p>
              <p className="mt-1 font-mono text-sm break-all text-faded">{uri}</p>
            </div>
            {role === "owner" && (
              <button
                type="button"
                onClick={() => sign([{ decision: "vouch", scope }])}
                className={BUTTON.plain}
              >
                I wrote it
              </button>
            )}
          </li>
        ))}
      </ul>
      {window}
    </>
  );
}
