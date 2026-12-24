"use client";

import Form from "next/form";
import { useFormStatus } from "react-dom";

const BUDGETS = [400, 800, 1500, 3000];

const FIELD = "min-h-11 border border-rule bg-paper px-3 text-ink";

export function Ask({
  question,
  budget,
  scope,
  scopes,
}: {
  question: string;
  budget: number;
  scope: string;
  scopes: string[];
}) {
  return (
    <Form action="/" className="grid gap-3">
      <label htmlFor="q" className="text-lg font-medium">
        Ask the memory
      </label>
      <div className="flex flex-wrap gap-3">
        <input
          id="q"
          name="q"
          type="search"
          required
          maxLength={2000}
          defaultValue={question}
          placeholder="Why did we choose Postgres?"
          className={`${FIELD} min-w-0 flex-1 basis-72 text-lg`}
        />
        <Go />
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-3 text-faded">
        <label className="flex items-center gap-2">
          Token budget
          <select name="budget" defaultValue={budget} className={FIELD}>
            {[...new Set([...BUDGETS, budget])]
              .sort((a, b) => a - b)
              .map((size) => (
                <option key={size}>{size}</option>
              ))}
          </select>
        </label>
        <label className="flex min-w-0 items-center gap-2">
          Scope
          <select name="scope" defaultValue={scope} className={`${FIELD} min-w-0`}>
            <option value="">Everything</option>
            {scopes.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      </div>
    </Form>
  );
}

function Go() {
  const { pending } = useFormStatus();
  return (
    <button
      type="submit"
      aria-disabled={pending}
      className="min-h-11 cursor-pointer bg-stamp px-6 font-medium text-paper aria-disabled:cursor-default aria-disabled:opacity-70"
    >
      {pending ? "Searching" : "Recall"}
    </button>
  );
}
