import { expect, type Page, test } from "@playwright/test";
import { compose, expectAccessible, expectNoSidewaysScroll } from "./stack";

const verdict = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page) => page.getByRole("button", { name: "Check again" });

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
      await page.goto("/status");

      await expect(verdict(page)).toHaveText("Factkeeper is running");
      const checks = page.getByRole("list", { name: "Checks" }).getByRole("listitem");
      await expect(checks).toContainText(["API", "PostgreSQL 18", "pgvector 0.8", "revision"]);
      await expectNoSidewaysScroll(page);
      await expectAccessible(page);
    });
  }
}

test("can be used from the keyboard", async ({ page }) => {
  await page.goto("/status");
  await expect(verdict(page)).toHaveText("Factkeeper is running");

  const focused = () => button(page).evaluate((one) => one === document.activeElement);
  for (let presses = 0; presses < 20 && !(await focused()); presses++) {
    await page.keyboard.press("Tab");
  }
  await expect(button(page)).toBeFocused();
  const answer = page.waitForResponse((response) => response.ok());
  await page.keyboard.press("Enter");
  await answer;
  await expect(button(page)).toBeFocused();
});

test("explains that the API is down, and recovers without a reload", async ({ page }) => {
  compose("stop", "api");
  try {
    await page.goto("/status");
    await expect(verdict(page)).toHaveText("The API is not answering");
    await expect(page.getByText("docker compose logs api")).toBeVisible();
    await expectAccessible(page);
  } finally {
    compose("start", "--wait", "api");
  }
  await expectRecovery(page);
});

test("names the check that failed when the database is down", async ({ page }) => {
  compose("stop", "db");
  try {
    await page.goto("/status");
    await expect(verdict(page)).toHaveText("Factkeeper is not ready");
    await expect(page.getByText("The database check failed.")).toBeVisible();
    await expect(page.getByText("docker compose up -d db")).toBeVisible();
    await expectAccessible(page);
  } finally {
    compose("start", "--wait", "db");
  }
  await expectRecovery(page);
});

test("says that it is checking, and gives up on an API that hangs", async ({ page }) => {
  compose("pause", "api");
  try {
    await page.goto("/status", { waitUntil: "commit" });
    await expect(verdict(page)).toHaveText("Checking");
    await expect(verdict(page)).toHaveText("The API is not answering", { timeout: 10_000 });
    await expect(page.getByText("no answer within 5 seconds")).toBeVisible();
  } finally {
    compose("unpause", "api");
  }
  await expectRecovery(page);
});
