import type { Metadata } from "next";
import { Suspense } from "react";
import { Problem } from "@/components/problem";
import { openSource } from "@/lib/api";
import { Fact } from "./fact";
import { Passage } from "./passage";

export const metadata: Metadata = { title: "Source" };

type Props = PageProps<"/source/[handle]">;

export default function Page(props: Props) {
  return (
    <Suspense fallback={<div aria-busy="true" className="h-64 bg-bar" />}>
      <Source {...props} />
    </Suspense>
  );
}

async function Source({ params, searchParams }: Props) {
  const { handle } = await params;
  const { lines } = await searchParams;
  const result = await openSource(handle, 3000);
  if (!result.ok) {
    return (
      <>
        <h1 className="mb-6 text-2xl font-semibold">Source</h1>
        <Problem result={result} />
      </>
    );
  }
  const opened = result.value;
  if ("fact" in opened) return <Fact fact={opened.fact} />;
  const [first, last] = typeof lines === "string" ? lines.split("-").map(Number) : [];
  return <Passage opened={opened} first={first} last={last ?? first} />;
}
