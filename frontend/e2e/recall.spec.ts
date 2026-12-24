import { expect, type Page, test } from "@playwright/test";
import { compose, expectAccessible, expectNoSidewaysScroll, remember } from "./stack";

const question = (page: Page) => page.getByRole("searchbox", { name: "Ask the memory" });
const sources = (page: Page) => page.getByRole("list", { name: "Where it comes from" });

const STORAGE = `# Storage

We picked Postgres because one system is easier to run than three.

## Backups

A backup runs every night at two o'clock and is kept for thirty days.
`;

// This one comes first, while the database of this stack is still empty.
test("says how to begin when nothing is stored", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Nothing is stored yet")).toBeVisible();
  await expect(page.getByText("factkeeper add path/to/your/project")).toBeVisible();
  await expectAccessible(page);
});

test.describe("with documents", () => {
  test.beforeAll(async ({ request }) => {
    await remember(request, "shop", { "docs/storage.md": STORAGE });
    await remember(request, "bakery", { "recipe.md": "Bread needs forty minutes in the oven." });
  });

  for (const width of [1280, 375]) {
    for (const colorScheme of ["light", "dark"] as const) {
      test(`answers with sources at ${width} px in ${colorScheme} mode`, async ({ page }) => {
        await page.emulateMedia({ colorScheme });
        await page.setViewportSize({ width, height: 800 });
        await page.goto("/");
        await question(page).fill("Why did we choose Postgres?");
        await question(page).press("Enter");

        await expect(page.getByRole("status")).toContainText("of 800 tokens");
        await expect(sources(page).getByRole("listitem").first()).toContainText(
          "shop: docs/storage.md",
        );
        const text = page.getByRole("region", { name: "What the agent reads" });
        await expect(text).toContainText("shop: docs/storage.md (2026-03-04)");
        await expectNoSidewaysScroll(page);
        await expectAccessible(page);
      });
    }
  }

  test("follows a citation to the lines in the document, and back", async ({ page }) => {
    await page.goto("/?q=When+does+the+backup+run%3F");
    await sources(page).getByRole("link").first().click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("docs/storage.md");
    await expect(page.getByText(/lines \d+ to \d+/)).toBeVisible();
    // The page we came from stays in the document, hidden, so that going back is instant.
    const text = page.getByText("kept for thirty days").filter({ visible: true });
    await expect(text).toBeVisible();
    await expectAccessible(page);
    await page.goBack();
    await expect(question(page)).toHaveValue("When does the backup run?");
  });

  test("keeps to the scope and the budget", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Scope").selectOption("bakery");
    await page.getByLabel("Token budget").selectOption("400");
    await question(page).fill("How long does bread need?");
    await question(page).press("Enter");
    await expect(page.getByRole("status")).toContainText("of 400 tokens");
    await expect(sources(page).getByRole("listitem")).toHaveCount(1);
    await expect(page.getByLabel("Scope")).toHaveValue("bakery");
  });

  test("admits that it knows nothing", async ({ page }) => {
    await page.goto("/?q=Who+won+the+football+match+in+1998%3F");
    await expect(page.getByRole("status")).toContainText("Nothing relevant found");
    await expect(sources(page)).toHaveCount(0);
    await expectAccessible(page);
  });

  test("explains a citation that does not exist", async ({ page }) => {
    await page.goto("/source/P999999");
    await expect(page.getByRole("alert").filter({ hasText: "no passage P999999" })).toBeVisible();
    await expectAccessible(page);
  });

  test("leads to the status page when the API is down", async ({ page }) => {
    compose("stop", "api");
    try {
      await page.goto("/");
      await expect(page.getByText("The API is not answering")).toBeVisible();
      await page.getByRole("link", { name: "status page" }).click();
      await expect(page.getByText("docker compose logs api")).toBeVisible();
    } finally {
      compose("start", "--wait", "api");
    }
  });
});
