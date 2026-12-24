"use client";

import { useState, useTransition } from "react";
import { askToJoin, askToSignIn, join, signIn } from "@/lib/actions";
import type { Failure, Result } from "@/lib/api";
import { askPasskey, createPasskey, thisDevice } from "@/lib/passkeys";
import { BUTTON, FIELD } from "./button";
import { Problem } from "./problem";

type Json = Record<string, unknown>;

export function SignIn({ next }: { next: string }) {
  return (
    <PasskeyForm
      label="Sign in with a passkey"
      ask={askToSignIn}
      answer={askPasskey}
      send={(credential) => signIn(credential, next)}
    />
  );
}

/** Create a passkey, for the first owner by name, or for somebody with the code of an invitation. */
export function Join({ code }: { code: string | null }) {
  const [name, setName] = useState("");
  return (
    <PasskeyForm
      label="Create a passkey"
      ask={() => askToJoin(name, code)}
      answer={createPasskey}
      send={(credential) => join(credential, thisDevice())}
    >
      {code === null && (
        <label className="grid gap-1">
          Your name
          <input
            required
            maxLength={100}
            autoComplete="name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={`${FIELD} max-w-sm`}
          />
        </label>
      )}
    </PasskeyForm>
  );
}

function PasskeyForm({
  label,
  ask,
  answer,
  send,
  children,
}: {
  label: string;
  ask: () => Promise<Result<Json>>;
  answer: (options: Json) => Promise<{ ok: true; value: Json } | Failure>;
  send: (credential: Json) => Promise<Failure>;
  children?: React.ReactNode;
}) {
  const [problem, setProblem] = useState<Failure | null>(null);
  const [busy, startTransition] = useTransition();
  return (
    <form
      className="mt-6 grid justify-items-start gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy) return;
        setProblem(null);
        startTransition(async () => {
          const asked = await ask();
          if (!asked.ok) return setProblem(asked);
          const answered = await answer(asked.value);
          // When this works, it leads to the next page and does not come back.
          setProblem(answered.ok ? await send(answered.value) : answered);
        });
      }}
    >
      {children}
      <button type="submit" aria-disabled={busy} className={BUTTON.main}>
        {label}
      </button>
      {problem && <Problem result={problem} />}
    </form>
  );
}
