import type { Metadata } from "next";
import { Suspense } from "react";
import { Checking, Status } from "./status";

export const metadata: Metadata = { title: "Status" };

export default function Page() {
  return (
    <Suspense fallback={<Checking />}>
      <Status />
    </Suspense>
  );
}
