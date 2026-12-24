import { type Check, getReadiness } from "@/lib/api";
import { CheckAgain } from "./check-again";

const LABEL: Record<Check["state"], string> = {
  ok: "OK",
  failed: "Failed",
  skipped: "Not checked",
};

/** Ask the API now, and say in one sentence whether Factkeeper can work. */
export async function Status() {
  const readiness = await getReadiness();

  if (!readiness.answered) {
    return (
      <Verdict title="The API is not answering" explanation={readiness.reason}>
        <Ledger
          checks={[
            {
              name: "API",
              state: "failed",
              detail: "no answer",
              fix: "Run `docker compose ps` to see if it is up, and `docker compose logs api` to see why not.",
            },
          ]}
        />
      </Verdict>
    );
  }

  const { report, ms } = readiness;
  const failed = report.checks.find((check) => check.state === "failed");
  return (
    <Verdict
      title={report.ready ? "Factkeeper is running" : "Factkeeper is not ready"}
      explanation={
        failed
          ? `The ${failed.name} check failed.`
          : "The API, the database and its tables are in place."
      }
    >
      <Ledger
        checks={[
          {
            name: "API",
            state: "ok",
            detail: `Factkeeper ${report.version}, answered in ${ms} ms`,
            fix: null,
          },
          ...report.checks,
        ]}
      />
    </Verdict>
  );
}

/** What stands in for the answer while it is on its way. */
export function Checking() {
  return (
    <section aria-busy="true">
      <h1 className="text-3xl font-semibold sm:text-4xl">Checking</h1>
      <p className="mt-2 text-lg text-faded">Asking the API whether everything is in place.</p>
      <div className="mt-8 h-56 border-y border-rule bg-bar motion-safe:animate-pulse" />
    </section>
  );
}

function Verdict({
  title,
  explanation,
  children,
}: {
  title: string;
  explanation: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <div aria-live="polite">
        <h1 className="text-3xl font-semibold text-balance sm:text-4xl">{title}</h1>
        <p className="mt-2 text-lg text-faded">{explanation}</p>
      </div>
      {children}
      <CheckAgain />
    </section>
  );
}

function Ledger({ checks }: { checks: Check[] }) {
  return (
    <ul aria-label="Checks" className="mt-8 border-t border-rule">
      {checks.map((check) => (
        <li key={check.name} className="border-b border-rule px-3 py-3 odd:bg-bar sm:px-4">
          <div className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 sm:grid-cols-[8rem_1fr_auto]">
            <span className="font-medium first-letter:uppercase">{check.name}</span>
            <span
              className={
                check.state === "failed"
                  ? "font-semibold text-red sm:order-last"
                  : check.state === "ok"
                    ? "text-stamp sm:order-last"
                    : "text-faded sm:order-last"
              }
            >
              {LABEL[check.state]}
            </span>
            <span className="col-span-2 font-mono text-sm leading-6 text-faded sm:col-span-1">
              {check.detail}
            </span>
          </div>
          {check.fix && (
            <p className="mt-2 sm:ml-36">
              <WithCommands text={check.fix} />
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

/** The API marks commands with backticks. Show them as commands. */
function WithCommands({ text }: { text: string }) {
  return text.split("`").map((part, index) =>
    index % 2 === 1 ? (
      <code key={index} className="font-mono text-[0.9em] text-ink">
        {part}
      </code>
    ) : (
      part
    ),
  );
}
