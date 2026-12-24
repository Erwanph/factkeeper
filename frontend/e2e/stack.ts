import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { type APIRequestContext, expect, type Page } from "@playwright/test";
import { type AxeResults, source as axeSource } from "axe-core";

/** These tests get their own stack, so they never touch the memory you work with. */
const PORTS = { FACTKEEPER_WEB_PORT: "3190", FACTKEEPER_API_PORT: "8190", FACTKEEPER_DB_PORT: "5590" };
export const WEB = `http://127.0.0.1:${PORTS.FACTKEEPER_WEB_PORT}`;
const API = `http://127.0.0.1:${PORTS.FACTKEEPER_API_PORT}`;

/** Start, break and repair the stack, the way a real outage would. */
export function compose(...command: string[]) {
  execFileSync("docker", ["compose", ...command], {
    cwd: "..",
    stdio: "pipe",
    env: { ...process.env, ...PORTS, COMPOSE_PROJECT_NAME: "factkeeper-e2e" },
  });
}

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
