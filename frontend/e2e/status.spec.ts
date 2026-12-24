import { execFileSync } from "node:child_process";
import { expect, type Page, test } from "@playwright/test";
import { type AxeResults, source as axeSource } from "axe-core";

const verdict = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page) => page.getByRole("button", { name: "Check again" });

/** Break and repair the running stack, the way a real outage would. */
function compose(...command: string[]) {
  execFileSync("docker", ["compose", ...command], { cwd: "..", stdio: "pipe" });
}

async function expectAccessible(page: Page) {
  await page.evaluate(axeSource);
  const { violations } = await page.evaluate<AxeResults>("axe.run()");
  expect(violations.map((rule) => [rule.id, rule.nodes.map((node) => node.html)])).toEqual([]);
}

async function expectRecovery(page: Page) {
  await expect(async () => {
    await button(page).click();
    await expect(verdict(page)).toHaveText("Factkeeper is running", { timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

for (const width of [1280, 375]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`reports a healthy stack at ${width} px in ${colorScheme} mode`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.setViewportSize({ width, height: 800 });
      await page.goto("/");

      await expect(verdict(page)).toHaveText("Factkeeper is running");
      const checks = page.getByRole("list", { name: "Checks" }).getByRole("listitem");
      await expect(checks).toContainText(["API", "PostgreSQL 18", "pgvector 0.8", "revision"]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await expectAccessible(page);
    });
  }
}

test("can be used from the keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(verdict(page)).toHaveText("Factkeeper is running");

  await page.keyboard.press("Tab");
  await expect(button(page)).toBeFocused();
  const answer = page.waitForResponse((response) => response.ok());
  await page.keyboard.press("Enter");
  await answer;
  await expect(button(page)).toBeFocused();
});

test("explains that the API is down, and recovers without a reload", async ({ page }) => {
  compose("stop", "api");
  try {
    await page.goto("/");
    await expect(verdict(page)).toHaveText("The API is not answering");
    await expect(page.getByText("docker compose logs api")).toBeVisible();
    await expectAccessible(page);
  } finally {
    compose("start", "api");
  }
  await expectRecovery(page);
});

test("names the check that failed when the database is down", async ({ page }) => {
  compose("stop", "db");
  try {
    await page.goto("/");
    await expect(verdict(page)).toHaveText("Factkeeper is not ready");
    await expect(page.getByText("The database check failed.")).toBeVisible();
    await expect(page.getByText("docker compose up -d db")).toBeVisible();
    await expectAccessible(page);
  } finally {
    compose("start", "db");
  }
  await expectRecovery(page);
});

test("says that it is checking, and gives up on an API that hangs", async ({ page }) => {
  compose("pause", "api");
  try {
    await page.goto("/", { waitUntil: "commit" });
    await expect(verdict(page)).toHaveText("Checking");
    await expect(verdict(page)).toHaveText("The API is not answering", { timeout: 10_000 });
    await expect(page.getByText("no answer within 5 seconds")).toBeVisible();
  } finally {
    compose("unpause", "api");
  }
  await expectRecovery(page);
});
