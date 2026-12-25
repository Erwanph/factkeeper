import { expect } from "@playwright/test";
import { asRina as test } from "./person";
import { expectAccessible, expectNoSidewaysScroll, propose, remember } from "./stack";

const PAGES: [string, string][] = [
  ["/?q=What+do+we+pay+with%3F", "What the agent reads"],
  ["/inbox", "It rests on"],
  ["/graph", "Point at a line"],
  ["/connect", "Create a token"],
  ["/activity", "Who asked"],
  ["/benchmark", "docs/benchmark-protocol.md"],
  ["/access", "Accounts|No program"],
  ["/source/F1", "Where it comes from"],
  ["/source/P1", "lines"],
];

test.beforeAll(async ({ request }) => {
  const evidence = "Customers pay with Stripe since the spring.";
  await remember(request, "money", { "pay.md": evidence });
  await propose(request, {
    subject: "Customers",
    relation: "pay with",
    object: "Stripe",
    evidence,
  });
});

for (const [path, words] of PAGES) {
  test(`${path} fits every screen and can be read by everybody`, async ({ page }) => {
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
  });
}
