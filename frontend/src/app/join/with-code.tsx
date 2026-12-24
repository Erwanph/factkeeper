"use client";

import { useSyncExternalStore } from "react";
import { Join } from "@/components/passkey-button";

const onChange = (changed: () => void) => {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
};

/** The code stands behind the "#" of the link, where no server gets to see it. */
export function WithCode() {
  const code = useSyncExternalStore(
    onChange,
    () => window.location.hash.slice(1),
    () => null,
  );
  if (code === null) return <div className="mt-6 h-11" />;
  if (code) return <Join code={code} />;
  return <p className="mt-6 text-red">This link is incomplete. Ask for the whole link again.</p>;
}
