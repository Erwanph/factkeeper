import "server-only";
import { cookies } from "next/headers";
import { cache } from "react";
import type {
  Access,
  Activity,
  Answer,
  Event,
  Graph,
  Inbox,
  Me,
  Opened,
  OpenedFact,
  RecallRequest,
  Report,
  Scope,
  SignedDocument,
  Welcome,
} from "./schema";

// Only the server talks to the API. The browser never learns its address or its token.
const API_URL = process.env.FACTKEEPER_API_URL ?? "http://127.0.0.1:8100";
const TIMEOUT_MS = 5000;
const HEADERS = { "User-Agent": "factkeeper-web/0.1.0" };

/** The cookie that holds the session of a signed-in person. Scripts cannot read it. */
export const SESSION = "factkeeper_session";

/** What came back, or in one sentence why nothing did. */
export type Result<T> = { ok: true; value: T; ms: number } | Failure;
/** The status is empty when the API gave no answer, and 0 when the browser said no by itself. */
export type Failure = { ok: false; status: number | null; reason: string; hint?: string };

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

/** Send a request for whoever is signed in. With a body it is a POST. */
export async function ask<T>(path: string, body?: unknown): Promise<Result<T>> {
  const session = (await cookies()).get(SESSION)?.value;
  const headers: Record<string, string> = session ? { "Factkeeper-Session": session } : {};
  const started = performance.now();
  const response = await call(
    path,
    body === undefined
      ? { headers }
      : {
          method: "POST",
          body: JSON.stringify(body),
          headers: { ...headers, "Content-Type": "application/json" },
        },
  );
  if (typeof response === "string") return { ok: false, status: null, reason: response };
  if (response.ok) {
    const value = response.status === 204 ? null : await response.json();
    return { ok: true, value, ms: Math.round(performance.now() - started) };
  }
  const isProblem = response.headers.get("content-type")?.includes("problem+json");
  const problem: Problem = isProblem
    ? await response.json()
    : { detail: `It answered with status ${response.status}.` };
  return { ok: false, status: response.status, reason: problem.detail, hint: problem.hint };
}

const query = (values: Record<string, string | number | undefined>) => {
  const given = Object.entries(values).filter(([, value]) => value !== undefined && value !== "");
  return new URLSearchParams(given.map(([key, value]) => [key, String(value)])).toString();
};

/** Who is signed in. Asked once per page, however many parts of it want to know. */
export const getMe = cache(async (): Promise<Me | null> => {
  if (!(await cookies()).has(SESSION)) return null;
  const me = await ask<Me>("/v1/me");
  return me.ok ? me.value : null;
});

export const getWelcome = () => ask<Welcome>("/v1/welcome");

export const recall = (asked: RecallRequest) => ask<Answer>("/v1/recall", asked);

export const openSource = (handle: string, budget: number) =>
  ask<Opened | OpenedFact>(`/v1/open/${encodeURIComponent(handle)}?budget=${budget}`);

export const getScopes = () => ask<Scope[]>("/v1/scopes");

export const getInbox = (fact?: string) => ask<Inbox>(`/v1/inbox?${query({ fact })}`);

export const getGraph = (scope?: string) => ask<Graph>(`/v1/graph?${query({ scope })}`);

export const getAccess = () => ask<Access>("/v1/access");

export const getActivity = (kind?: Event["kind"], before?: string) =>
  ask<Activity>(`/v1/activity?${query({ kind, before })}`);

export async function getSignature(id: number): Promise<Result<SignedDocument | undefined>> {
  const found = await ask<SignedDocument[]>(`/v1/signatures?${query({ only: id })}`);
  return found.ok ? { ...found, value: found.value[0] } : found;
}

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
