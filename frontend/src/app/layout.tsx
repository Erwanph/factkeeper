import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Nav } from "@/components/nav";
import { getMe } from "@/lib/api";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Factkeeper", template: "%s · Factkeeper" },
  description: "Agent memory you can audit.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="mx-auto max-w-6xl px-4 py-4 sm:px-8 sm:py-6">
        <header className="flex flex-wrap items-center gap-x-10 border-b border-rule">
          <Link href="/" className="flex min-h-11 items-center text-lg font-semibold">
            Factkeeper
          </Link>
          <div className="order-last w-full md:order-none md:w-auto">
            <Suspense>
              <Nav
                waiting={
                  <Suspense>
                    <Waiting />
                  </Suspense>
                }
              />
            </Suspense>
          </div>
          <div className="ml-auto">
            <Suspense>
              <Me />
            </Suspense>
          </div>
        </header>
        <main className="mt-8 sm:mt-10">{children}</main>
      </body>
    </html>
  );
}

async function Waiting() {
  const me = await getMe();
  if (!me?.waiting) return null;
  return <span className="ml-1.5 font-mono text-sm text-stamp">{me.waiting}</span>;
}

async function Me() {
  const me = await getMe();
  return (
    <Link
      href={me ? "/access" : "/sign-in"}
      className="flex min-h-11 items-center text-faded hover:text-ink"
    >
      {me ? me.name : "Sign in"}
    </Link>
  );
}
