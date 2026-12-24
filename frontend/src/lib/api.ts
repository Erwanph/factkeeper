import "server-only";

// Only the server talks to the API. The browser never learns its address or its token.
const API_URL = process.env.FACTKEEPER_API_URL ?? "http://127.0.0.1:8100";
const TIMEOUT_MS = 5000;
const HEADERS = { "User-Agent": "factkeeper-web/0.1.0" };

/** What came back, or in one sentence why nothing did. */
export type Result<T> =
  | { ok: true; value: T; ms: number }
  | { ok: false; status: number | null; reason: string; hint?: string };

type Problem = { detail: string; hint?: string };

async function call(path: string, init?: RequestInit): Promise<Response | string> {
  try {
    return await fetch(`${API_URL}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
      ...init,
      headers: { ...HEADERS, ...init?.headers },
    });
  } catch (error) {
    const timedOut = error instanceof DOMException && error.name === "TimeoutError";
    return timedOut
      ? `It gave no answer within ${TIMEOUT_MS / 1000} seconds.`
      : "The web app could not connect to it.";
  }
}

async function ask<T>(path: string, body?: unknown): Promise<Result<T>> {
  const started = performance.now();
  const response = await call(
    path,
    body === undefined
      ? undefined
      : {
          method: "POST",
          body: JSON.stringify(body),
          headers: { "Content-Type": "application/json" },
        },
  );
  if (typeof response === "string") return { ok: false, status: null, reason: response };
  if (response.ok) {
    return { ok: true, value: await response.json(), ms: Math.round(performance.now() - started) };
  }
  const isProblem = response.headers.get("content-type")?.includes("problem+json");
  const problem: Problem = isProblem
    ? await response.json()
    : { detail: `It answered with status ${response.status}.` };
  return { ok: false, status: response.status, reason: problem.detail, hint: problem.hint };
}

export type Item = {
  handle: string;
  scope: string;
  path: string;
  heading: string | null;
  written_on: string | null;
  tokens: number;
  similarity: number;
  words: number;
};

export type Answer = {
  text: string;
  tokens: number;
  budget: number;
  found: boolean;
  items: Item[];
  left_out: number;
  ms: number;
};

export type Opened = {
  text: string;
  tokens: number;
  handle: string;
  scope: string;
  path: string;
  first_line: number;
  last_line: number;
  written_on: string | null;
  current: boolean;
};

export type Scope = { name: string; kind: string; uri: string; documents: number; passages: number };

export const recall = (query: string, budget: number, scope?: string) =>
  ask<Answer>("/v1/recall", { query, budget, scope: scope || null });

export const openSource = (handle: string, budget: number) =>
  ask<Opened>(`/v1/open/${encodeURIComponent(handle)}?budget=${budget}`);

export const getScopes = () => ask<Scope[]>("/v1/scopes");

export type Check = {
  name: string;
  state: "ok" | "failed" | "skipped";
  detail: string;
  fix: string | null;
};

type Report = { ready: boolean; version: string; checks: Check[] };

/** Ask the API whether it can work. A 503 is an answer too: it says which check failed. */
export async function getReadiness(): Promise<Result<Report>> {
  const started = performance.now();
  const response = await call("/health/ready");
  if (typeof response === "string") return { ok: false, status: null, reason: response };
  if (response.status !== 200 && response.status !== 503) {
    const reason = `It answered with status ${response.status}.`;
    return { ok: false, status: response.status, reason };
  }
  const value: Report = await response.json();
  return { ok: true, value, ms: Math.round(performance.now() - started) };
}
