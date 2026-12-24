import { Suspense } from "react";
import { Checking, Status } from "./status";

export default function Page() {
  return (
    <>
      <Suspense fallback={<Checking />}>
        <Status />
      </Suspense>
      <p className="mt-10 max-w-prose text-faded">
        This build starts, sets up its database and checks itself. It cannot store or recall
        anything yet.
      </p>
    </>
  );
}
