import "server-only";

// Only the server talks to the API. The browser never learns its address or, later, its token.
const API_URL = process.env.FACTKEEPER_API_URL ?? "http://127.0.0.1:8100";
const TIMEOUT_MS = 5000;

export type Check = {
  name: string;
  state: "ok" | "failed" | "skipped";
  detail: string;
  fix: string | null;
};

type Report = { ready: boolean; version: string; checks: Check[] };

export type Readiness =
  | { answered: true; ms: number; report: Report }
  | { answered: false; reason: string };

/** Ask the API whether it can work. A 503 is an answer too: it says which check failed. */
export async function getReadiness(): Promise<Readiness> {
  const started = performance.now();
  try {
    const response = await fetch(`${API_URL}/health/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (response.status !== 200 && response.status !== 503) {
      return { answered: false, reason: `It answered with status ${response.status}.` };
    }
    const report: Report = await response.json();
    return { answered: true, ms: Math.round(performance.now() - started), report };
  } catch (error) {
    const timedOut = error instanceof DOMException && error.name === "TimeoutError";
    return {
      answered: false,
      reason: timedOut
        ? `It gave no answer within ${TIMEOUT_MS / 1000} seconds.`
        : "The web app could not connect to it.",
    };
  }
}
