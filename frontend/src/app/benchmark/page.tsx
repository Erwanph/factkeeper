import type { Metadata } from "next";
import { WithCommands } from "@/components/with-commands";
import results from "./results.json";

export const metadata: Metadata = { title: "Benchmark" };

/** Written by `python -m benchmark`. This page shows it and computes nothing. */
type Part = {
  title: string;
  about: string;
  summary: string | null; // nothing was measured yet when this is empty
  bars: Bar[];
  tables: Table[];
  checks: string[];
};
type Bar = { name: string; value: number | null; low: number | null; high: number | null };
type Table = { title: string; about: string; head: string[]; rows: string[][] };

export default function Page() {
  const parts: Part[] = results.parts;
  return (
    <>
      <h1 className="text-2xl font-semibold">Benchmark</h1>
      <p className="mt-2 max-w-prose text-faded">
        Every number here comes from result files in the repository, and one command computes the
        tables from them again. The rules are in docs/benchmark-protocol.md.
      </p>
      {parts.map(({ title, about, summary, bars, tables, checks }) => (
        <section key={title} aria-label={title} className="mt-12">
          <h2 className="text-xl font-semibold">{title}</h2>
          <p className="mt-2 max-w-prose">{about}</p>
          <p className="mt-2 max-w-prose text-faded">
            {summary ? <WithCommands text={summary} /> : "Not measured yet."}
          </p>
          {bars.length > 0 && <Costs bars={bars} />}
          {tables.map((table, index) => (
            <Numbers key={index} table={table} />
          ))}
          {checks.length > 0 && (
            <ul className="mt-6 grid max-w-prose list-disc gap-1 pl-5 text-faded">
              {checks.map((check) => (
                <li key={check}>
                  <WithCommands text={check} />
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </>
  );
}

const cents = (value: number | null) => value?.toFixed(2) ?? "no limit";

/** Cents for one correct answer. The thin line is the 95% interval. */
function Costs({ bars }: { bars: Bar[] }) {
  const known = bars.flatMap(({ value, high }) => [value, high]).filter((one) => one !== null);
  const most = Math.max(...known, 0.01);
  const share = (value: number | null) => `${((value ?? most) / most) * 100}%`;
  return (
    <figure className="mt-6">
      <figcaption className="font-medium">
        US cents for one correct answer, with reading the project in
      </figcaption>
      <ul className="mt-3 grid gap-3">
        {bars.map(({ name, value, low, high }) => (
          <li
            key={name}
            className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[14rem_minmax(0,1fr)_13rem]"
          >
            <span>{name}</span>
            <span aria-hidden className="relative h-5 border-l border-faded">
              <span
                className="absolute inset-y-0 left-0 rounded-r bg-stamp"
                style={{ width: share(value) }}
              />
              <span
                className="absolute top-1/2 h-px bg-ink outline outline-paper"
                style={{ left: share(low), right: `calc(100% - ${share(high)})` }}
              />
            </span>
            <span className="font-mono text-sm">
              {cents(value)}{" "}
              <span className="text-faded">
                ({cents(low)} to {cents(high)})
              </span>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

function Numbers({ table: { title, about, head, rows } }: { table: Table }) {
  return (
    <div className="mt-8">
      <h3 className="font-medium">{title}</h3>
      {about && <p className="mt-1 max-w-prose text-faded">{about}</p>}
      <div className="mt-3 overflow-x-auto" tabIndex={0} role="region" aria-label={title}>
        <table className="w-full text-left">
          <thead className="border-b border-rule text-faded">
            <tr>
              {head.map((name, index) => (
                <th
                  key={index}
                  className={`px-3 py-2 align-bottom font-normal ${index ? "text-right" : ""}`}
                >
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.join()} className="border-b border-rule odd:bg-bar">
                {row.map((cell, index) => (
                  <td
                    key={index}
                    className={`px-3 py-2 ${index ? "text-right font-mono text-sm whitespace-nowrap" : "min-w-40"}`}
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
