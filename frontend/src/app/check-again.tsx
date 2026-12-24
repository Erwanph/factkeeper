"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

export function CheckAgain() {
  const router = useRouter();
  const [checking, startTransition] = useTransition();

  return (
    <button
      type="button"
      // Kept focusable while it works, so a keyboard user does not lose their place.
      aria-disabled={checking}
      onClick={() => {
        if (!checking) startTransition(() => router.refresh());
      }}
      className="mt-6 min-h-11 cursor-pointer border border-stamp px-4 font-medium text-stamp hover:bg-bar aria-disabled:cursor-default aria-disabled:border-rule aria-disabled:text-faded"
    >
      {checking ? "Checking" : "Check again"}
    </button>
  );
}
