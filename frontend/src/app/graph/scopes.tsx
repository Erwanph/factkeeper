"use client";

/** Choosing a scope loads its graph at once. Without scripts, the Enter key sends the form. */
export function Scopes({
  names,
  chosen,
  className,
}: {
  names: string[];
  chosen: string;
  className: string;
}) {
  return (
    <label className="flex min-w-0 items-center gap-2 text-faded">
      Scope
      <select
        name="scope"
        defaultValue={chosen}
        onChange={(event) => event.target.form?.requestSubmit()}
        className={`${className} min-w-0`}
      >
        <option value="">Everything</option>
        {names.map((name) => (
          <option key={name}>{name}</option>
        ))}
      </select>
    </label>
  );
}
