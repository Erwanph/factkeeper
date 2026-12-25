import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { type APIRequestContext, expect, type Page } from "@playwright/test";
import { type AxeResults, source as axeSource } from "axe-core";

/** These tests get their own stack, so they never touch the memory you work with. */
const PORTS = {
  FACTKEEPER_WEB_PORT: "3190",
  FACTKEEPER_API_PORT: "8190",
  FACTKEEPER_DB_PORT: "5590",
};
/** A passkey belongs to a name and not to a number, so this one cannot be 127.0.0.1. */
export const WEB = `http://localhost:${PORTS.FACTKEEPER_WEB_PORT}`;
export const API = `http://127.0.0.1:${PORTS.FACTKEEPER_API_PORT}`;

/** Docker Compose for a stack of its own. */
export const composeWith =
  (env: Record<string, string>) =>
  (...command: string[]) =>
    execFileSync("docker", ["compose", ...command], {
      cwd: "..",
      stdio: "pipe",
      env: { ...process.env, ...env },
    });

/** Start, break and repair the stack, the way a real outage would. */
export const compose = composeWith({ ...PORTS, COMPOSE_PROJECT_NAME: "factkeeper-e2e" });

/** Store documents, the way the command line does it. */
export async function remember(
  request: APIRequestContext,
  scope: string,
  documents: Record<string, string>,
) {
  const files = Object.entries(documents).map(([path, body]) => ({
    path,
    sha256: createHash("sha256").update(body).digest("hex"),
  }));
  const plan = await request.post(`${API}/v1/sync`, { data: { name: scope, uri: scope, files } });
  expect(plan.ok()).toBe(true);
  for (const path of (await plan.json()).wanted) {
    const data = { scope, path, body: documents[path], written_on: "2026-03-04" };
    expect((await request.put(`${API}/v1/documents`, { data })).ok()).toBe(true);
  }
}

type Proposal = Record<"subject" | "relation" | "object" | "evidence", string> &
  Partial<Record<"scope" | "since" | "replaces", string>>;

/** Propose a fact, the way an agent does it. Gives back what to cite it by, such as F12. */
export async function propose(request: APIRequestContext, data: Proposal): Promise<string> {
  const headers = { "User-Agent": "factkeeper-mcp/0.1.0 (Claude Code)" };
  const answer = await request.post(`${API}/v1/facts`, { data, headers });
  expect(answer.ok(), await answer.text()).toBe(true);
  return (await answer.json()).fact.handle;
}

export async function expectAccessible(page: Page) {
  await page.evaluate(axeSource);
  const { violations } = await page.evaluate<AxeResults>("axe.run()");
  expect(violations.map((rule) => [rule.id, rule.nodes.map((node) => node.html)])).toEqual([]);
}

/** Nothing may stick out to the right, on a phone or on a desktop. */
export async function expectNoSidewaysScroll(page: Page) {
  const [content, window] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
  ]);
  expect(content).toBeLessThanOrEqual(window);
}

/** On a desktop and on a phone, in light and in dark. */
export async function expectFitsEveryScreen(page: Page, path: string, words: string) {
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(path);
    await expect(page.locator("main")).toContainText(new RegExp(words));
    await expectNoSidewaysScroll(page);
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme });
      await expectAccessible(page);
    }
  }
}
