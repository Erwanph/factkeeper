"use client";

import Form from "next/form";
import { useFormStatus } from "react-dom";
import { BUTTON, FIELD } from "@/components/button";
import type { Asked } from "./page";

const BUDGETS = [400, 800, 1500, 3000];

export function Ask({ asked, scopes }: { asked: Asked; scopes: string[] }) {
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
          defaultValue={asked.question}
          placeholder="Why did we choose Postgres?"
          className={`${FIELD} min-w-0 flex-1 basis-72 text-lg`}
        />
        <Go />
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-3 text-faded">
        <label className="flex items-center gap-2">
          Token budget
          <select name="budget" defaultValue={asked.budget} className={FIELD}>
            {[...new Set([...BUDGETS, asked.budget])]
              .sort((a, b) => a - b)
              .map((size) => (
                <option key={size}>{size}</option>
              ))}
          </select>
        </label>
        <label className="flex min-w-0 items-center gap-2">
          Scope
          <select name="scope" defaultValue={asked.scope} className={`${FIELD} min-w-0`}>
            <option value="">Everything</option>
            {scopes.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          As of
          <input type="date" name="day" defaultValue={asked.day} className={FIELD} />
        </label>
      </div>
    </Form>
  );
}

function Go() {
  const { pending } = useFormStatus();
  return (
    <button type="submit" aria-disabled={pending} className={`${BUTTON.main} px-6`}>
      {pending ? "Searching" : "Recall"}
    </button>
  );
}
