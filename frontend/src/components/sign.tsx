"use client";

import { useId, useRef, useState, useTransition } from "react";
import { askToDecide, decide } from "@/lib/actions";
import type { Failure } from "@/lib/api";
import { askPasskey } from "@/lib/passkeys";
import type { Asked, Done, Wanted } from "@/lib/schema";
import { BUTTON } from "./button";
import { Problem } from "./problem";

export type Decision = Wanted["decisions"][number];

/**
 * Whatever changes what counts as true, or who gets in, goes through this window. It shows what the
 * service is about to do, and the passkey signs that text.
 */
export function useSigning(onDone: (done: Done[]) => void) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [asked, setAsked] = useState<Asked | null>(null);
  const [problem, setProblem] = useState<Failure | null>(null);
  const [busy, startTransition] = useTransition();

  const sign = (decisions: Decision[]) => {
    setAsked(null);
    setProblem(null);
    dialog.current?.showModal();
    startTransition(async () => {
      const answer = await askToDecide(decisions);
      if (answer.ok) setAsked(answer.value);
      else setProblem(answer);
    });
  };

  const confirm = ({ options, document }: Asked) => {
    if (busy) return;
    setProblem(null);
    startTransition(async () => {
      const signed = await askPasskey(options, document);
      if (!signed.ok) return setProblem(signed);
      const done = await decide(signed.value);
      if (!done.ok) {
        setAsked(null);
        return setProblem(done);
      }
      dialog.current?.close();
      onDone(done.value);
    });
  };

  const window = (
    <dialog
      ref={dialog}
      aria-labelledby={title}
      className="m-auto w-full max-w-2xl border border-rule bg-paper p-5 text-ink backdrop:bg-paper/80 sm:p-8"
    >
      <h2 id={title} className="text-2xl font-semibold">
        What you sign
      </h2>
      <div aria-live="polite" aria-busy={busy}>
        {asked && <Document text={asked.document} />}
        {!asked && !problem && <div className="mt-4 h-24 bg-bar" />}
      </div>
      {problem && (
        <div className="mt-4">
          <Problem result={problem} />
        </div>
      )}
      <div className="mt-6 flex flex-wrap gap-3">
        {asked && (
          <button
            type="button"
            autoFocus
            aria-disabled={busy}
            onClick={() => confirm(asked)}
            className={BUTTON.main}
          >
            Sign with your passkey
          </button>
        )}
        <button type="button" onClick={() => dialog.current?.close()} className={BUTTON.plain}>
          Close
        </button>
      </div>
    </dialog>
  );
  return { sign, window };
}

/** The parts of a described decision that this page puts into words. See decisions.py. */
type Described = {
  decision: Decision["decision"];
  fact?: string;
  statement?: string;
  counts?: { statement: string; since?: string; until?: string }[];
  ends?: { fact: string; statement: string }[];
  scope?: string;
  uri?: string;
  name?: string;
  role?: string;
  scopes?: string[];
  account?: string;
  issuer?: string;
  days?: number;
  what?: string;
  fingerprint?: string;
};

function Document({ text }: { text: string }) {
  const { decisions }: { decisions: Described[] } = JSON.parse(text);
  return (
    <>
      <ol className="mt-4 max-h-[50vh] overflow-y-auto border-t border-rule" tabIndex={0}>
        {decisions.map((one, index) => (
          <li key={index} className="border-b border-rule px-3 py-3 odd:bg-bar">
            <InWords one={one} />
          </li>
        ))}
      </ol>
      <details className="mt-4">
        <summary className="cursor-pointer text-faded">The exact text</summary>
        <pre className="mt-2 max-h-60 overflow-auto border-y border-rule bg-bar px-4 py-3 font-mono text-xs leading-5 whitespace-pre-wrap">
          {text}
        </pre>
      </details>
    </>
  );
}

function InWords({ one }: { one: Described }) {
  const [title, about] = summary(one);
  return (
    <>
      <p>
        <span className="font-medium">{title}</span> {about}
      </p>
      {one.decision === "correct" &&
        one.counts?.map(({ statement }) => <Then key={statement}>Now it says: {statement}</Then>)}
      {one.decision === "reject" &&
        one.counts?.map(({ statement }) => <Then key={statement}>Counts again: {statement}</Then>)}
      {one.ends?.map(({ fact, statement }) => (
        <Then key={fact}>
          Ends {fact}: {statement}
        </Then>
      ))}
    </>
  );
}

const Then = ({ children }: { children: React.ReactNode }) => (
  <p className="mt-1 border-l-2 border-rule pl-3 text-faded">{children}</p>
);

function summary(one: Described): [string, string] {
  switch (one.decision) {
    case "approve":
      return [`Approve ${one.fact}:`, one.statement ?? ""];
    case "reject":
      return [`Reject ${one.fact}:`, one.statement ?? ""];
    case "correct":
      return [`Correct ${one.fact}:`, one.statement ?? ""];
    case "vouch":
      return [`You wrote ${one.scope}.`, `What a model reads in it counts. ${one.uri}`];
    case "disown":
      return [`You did not write ${one.scope}.`, "What a model reads in it waits for a person."];
    case "invite":
      return [`Invite ${one.name}`, `as ${one.role}. The link works once, for 7 days.`];
    case "add_device":
      return ["Add another device", `for ${one.name}. The link works once, for 7 days.`];
    case "create_token":
      return [
        `Create the token ${one.name},`,
        `which may ${one.scopes?.join(", ")} ${one.days ? `for ${one.days} days` : "until you revoke it"}.`,
      ];
    case "let_in":
      return [
        `Let ${one.name} in,`,
        `which may ${one.scopes?.join(", ")} until you revoke it. Account ${one.account} at ${one.issuer}`,
      ];
    case "revoke":
      return [`Revoke the ${one.what} ${one.name}.`, one.fingerprint ?? ""];
  }
}
