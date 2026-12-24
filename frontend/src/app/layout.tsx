import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Factkeeper",
  description: "Agent memory you can audit.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="mx-auto max-w-3xl px-4 py-6 sm:px-8 sm:py-10">
        <header className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <p className="text-lg font-semibold">Factkeeper</p>
          <p className="text-sm text-faded">Agent memory you can audit</p>
        </header>
        <main className="mt-10 sm:mt-16">{children}</main>
      </body>
    </html>
  );
}
