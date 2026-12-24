"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

const EVERY_MS = 5000;
const TIMES = 120; // ten minutes, because a forgotten tab should not keep a database awake

/** Asks the service for news while somebody is looking. */
export function LookAgain() {
  const router = useRouter();
  useEffect(() => {
    let left = TIMES;
    const timer = setInterval(() => {
      if (document.hidden) return;
      router.refresh();
      left -= 1;
      if (left === 0) clearInterval(timer);
    }, EVERY_MS);
    return () => clearInterval(timer);
  }, [router]);
  return null;
}
