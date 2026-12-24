import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Nav } from "@/components/nav";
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
          <Suspense>
            <Nav />
          </Suspense>
        </header>
        <main className="mt-8 sm:mt-10">{children}</main>
      </body>
    </html>
  );
}
