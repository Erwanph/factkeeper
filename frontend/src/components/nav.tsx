"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const PAGES = [
  ["/", "Recall"],
  ["/inbox", "Inbox"],
  ["/graph", "Graph"],
  ["/connect", "Connect"],
  ["/activity", "Activity"],
  ["/benchmark", "Benchmark"],
] as const;

export function Nav({ waiting }: { waiting: ReactNode }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex flex-wrap gap-x-5">
      {PAGES.map(([href, name]) => (
        <Link
          key={href}
          href={href}
          aria-current={path === href ? "page" : undefined}
          className="-mb-px flex min-h-11 items-center border-b-2 border-transparent text-faded hover:text-ink aria-[current=page]:border-stamp aria-[current=page]:font-medium aria-[current=page]:text-ink"
        >
          {name}
          {href === "/inbox" && waiting}
        </Link>
      ))}
    </nav>
  );
}
