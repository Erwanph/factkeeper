"use server";

import { refresh } from "next/cache";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { ask, type Failure, type Result, SESSION } from "./api";
import type { Asked, Done, SignedIn, Wanted } from "./schema";

// The browser reaches the API only through these. The API checks everything that they pass on.

type Json = Record<string, unknown>;

export const askToJoin = async (name: string, code: string | null): Promise<Result<Json>> =>
  ask("/v1/join/ask", { name, code });

export const join = async (credential: Json, device: string): Promise<Failure> =>
  enter(await ask("/v1/join", { credential, device }), "/inbox");

export const askToSignIn = async (): Promise<Result<Json>> => ask("/v1/sign-in/ask", {});

export const signIn = async (credential: Json, next: string): Promise<Failure> =>
  enter(await ask("/v1/sign-in", { credential }), next);

async function enter(result: Result<SignedIn>, next: string): Promise<Failure> {
  if (!result.ok) return result;
  // The address the browser sees, also when something in front of this server ends the encryption.
  const secure = (await headers()).get("origin")?.startsWith("https:") ?? false;
  (await cookies()).set(SESSION, result.value.token, {
    httpOnly: true,
    sameSite: "lax",
    secure,
    maxAge: 7 * 24 * 60 * 60, // as long as the API keeps the session
  });
  // Only to a page of this app, whatever the link that led here says.
  redirect(new URL(next, "http://here").origin === "http://here" ? next : "/inbox");
}

export async function signOut() {
  await ask("/v1/sign-out", {});
  (await cookies()).delete(SESSION);
  redirect("/sign-in");
}

export const askToDecide = async (decisions: Wanted["decisions"]): Promise<Result<Asked>> =>
  ask("/v1/decisions/ask", { decisions });

export async function decide(credential: Json): Promise<Result<Done[]>> {
  const done = await ask<Done[]>("/v1/decisions", { credential });
  // Also after a refusal, because then something has changed that the page does not show yet.
  refresh();
  return done;
}
