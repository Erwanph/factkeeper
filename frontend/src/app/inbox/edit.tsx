"use client";

import { useState } from "react";
import { BUTTON, FIELD } from "@/components/button";
import type { Decision } from "@/components/sign";
import type { FactView } from "@/lib/schema";

/** Say in your own words what the same text says. The fact as it was is rejected. */
export function Edit({
  fact,
  ends,
  onSave,
  onCancel,
}: {
  fact: FactView;
  ends?: string;
  onSave: (decision: Decision) => void;
  onCancel: () => void;
}) {
  const [subject, setSubject] = useState(fact.subject);
  const [relation, setRelation] = useState(fact.predicate);
  const [object, setObject] = useState(fact.object);
  const [since, setSince] = useState(fact.valid_from ?? "");
  const [until, setUntil] = useState(fact.valid_to ?? "");
  const [replaces, setReplaces] = useState(Boolean(ends));
  return (
    <form
      className="mt-3 grid gap-3"
      onKeyDown={(event) => {
        if (event.key === "Escape") onCancel();
      }}
      onSubmit={(event) => {
        event.preventDefault();
        onSave({
          decision: "correct",
          fact: fact.handle,
          subject: subject.trim(),
          relation: relation.trim(),
          object: object.trim(),
          since: since || null,
          until: until || null,
          replaces: replaces && ends ? ends : null,
        });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-3">
        <Text label="Subject" value={subject} onChange={setSubject} max={100} autoFocus />
        <Text label="Relation" value={relation} onChange={setRelation} max={100} />
        <Text label="Object" value={object} onChange={setObject} max={300} />
        <Day label="True since" value={since} onChange={setSince} />
        <Day label="Until" value={until} min={since} onChange={setUntil} />
      </div>
      {ends && (
        <label className="flex min-h-11 items-center gap-3">
          <input
            type="checkbox"
            checked={replaces}
            onChange={(event) => setReplaces(event.target.checked)}
            className="size-5 accent-stamp"
          />
          It ends {ends}
        </label>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={BUTTON.plain}>
          Keep this wording
        </button>
        <button type="button" onClick={onCancel} className={BUTTON.plain}>
          Cancel
        </button>
      </div>
    </form>
  );
}

type Field = { label: string; value: string; onChange: (value: string) => void };

function Text({
  label,
  value,
  onChange,
  max,
  autoFocus,
}: Field & { max: number; autoFocus?: boolean }) {
  return (
    <label className="grid gap-1">
      <span className="text-faded">{label}</span>
      <input
        required
        pattern=".*\S.*"
        maxLength={max}
        autoFocus={autoFocus}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${FIELD} w-full min-w-0`}
      />
    </label>
  );
}

function Day({ label, value, onChange, min }: Field & { min?: string }) {
  return (
    <label className="grid gap-1">
      <span className="text-faded">{label}</span>
      <input
        type="date"
        min={min}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${FIELD} w-full min-w-0`}
      />
    </label>
  );
}
