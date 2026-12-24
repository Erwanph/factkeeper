"use client";

import { useSyncExternalStore } from "react";

const never = () => () => {};

/** A moment in the reader's own time zone, which only their browser knows. */
export function When({ at, day = false }: { at: string; day?: boolean }) {
  const text = useSyncExternalStore(
    never,
    () => {
      const moment = new Date(at);
      const minutes = moment.getTime() / 60_000 - moment.getTimezoneOffset();
      return short(new Date(minutes * 60_000).toISOString());
    },
    () => `${short(at)} UTC`,
  );
  return (
    <time dateTime={at} className="whitespace-nowrap">
      {day ? text.slice(0, 10) : text}
    </time>
  );
}

const short = (iso: string) => iso.slice(0, 16).replace("T", " ");
