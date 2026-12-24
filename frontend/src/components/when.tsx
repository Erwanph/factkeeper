"use client";

import { useSyncExternalStore } from "react";

const never = () => () => {};

const here = (moment: Date) =>
  new Date(moment.getTime() - moment.getTimezoneOffset() * 60_000).toISOString();

/** The day it is for the reader. Until their browser says so, the server guesses. */
export const useToday = (guess: string) =>
  useSyncExternalStore(
    never,
    () => here(new Date()).slice(0, 10),
    () => guess,
  );

/** A moment in the reader's own time zone, which only their browser knows. */
export function When({ at, day = false }: { at: string; day?: boolean }) {
  const text = useSyncExternalStore(
    never,
    () => short(here(new Date(at))),
    () => `${short(at)} UTC`,
  );
  return (
    <time dateTime={at} className="whitespace-nowrap">
      {day ? text.slice(0, 10) : text}
    </time>
  );
}

const short = (iso: string) => iso.slice(0, 16).replace("T", " ");
