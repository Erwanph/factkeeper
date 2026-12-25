import { expect } from "@playwright/test";
import { keep, test } from "./person";
import { expectAccessible } from "./stack";

// The database of this stack is still empty. These run in this order, before all other tests.
test.describe.configure({ mode: "serial" });

test("says how to begin when nothing is stored", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Nothing is stored yet")).toBeVisible();
  await expect(page.getByText("factkeeper add path/to/your/project")).toBeVisible();
  await expectAccessible(page);
});

test("makes the first person with a passkey the owner", async ({ page, context }) => {
  await context.credentials.install();
  await page.goto("/inbox");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Nobody owns this memory yet");
  await expectAccessible(page);
  await page.getByLabel("Your name").fill("Rina");
  await page.getByRole("button", { name: "Create a passkey" }).click();

  await expect(page).toHaveURL("/inbox");
  await expect(page.getByText("Nothing waits for you.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Rina" })).toBeVisible();
  await keep(context, "rina");
});

test("asks everybody after that for an invitation", async ({ page }) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("button", { name: "Sign in with a passkey" })).toBeVisible();
  await expect(page.getByText("An owner can invite you")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create a passkey" })).toHaveCount(0);
  await expectAccessible(page);
});
