import { type APIRequestContext, expect, type Page } from "@playwright/test";
import { asRina as test, signs } from "./person";
import { expectAccessible, expectFitsEveryScreen, propose, remember } from "./stack";

// One story: an agent proposes facts, a person decides, and the memory answers with them.
test.describe.configure({ mode: "serial" });

/**
 * What an agent wrote down from the document below: subject, relation, object. The service only
 * looks for a sentence in the documents when it has at least five words.
 */
const FACTS: [string, string, string][] = [
  ["Checkout", "runs on", "Kubernetes 1.34"],
  ["Checkout", "is owned by", "the payments team"],
  ["Checkout", "keeps carts for", "14 days"],
  ["Invoices", "are stored in", "Postgres 18"],
  ["Invoices", "are kept for", "ten years"],
  ["Invoices", "are sent by", "Postmark"],
  ["Search", "runs on", "OpenSearch 3"],
  ["Search", "is rebuilt every", "Sunday night"],
  ["Images", "are served by", "Cloudflare"],
  ["Images", "may be at most", "5 MB"],
  ["Sign-in", "is handled by", "Keycloak 26"],
  ["Sign-in", "locks an account after", "five wrong passwords"],
  ["Backups", "run every", "six hours"],
  ["Backups", "are encrypted with", "a key in Vault"],
  ["Alerts", "go to", "the on-call channel"],
  ["Releases", "happen on", "Tuesday and Thursday"],
  ["Releases", "need the approval of", "two people"],
  ["The mobile app", "is written in", "Flutter"],
  ["The mobile app", "supports", "Android 12 and later"],
  ["Refunds", "above 500 euros need", "a manager"],
];
const sentence = (fact: string[]) => `${fact.join(" ")}.`;
const HANDBOOK = ["# Handbook", "", ...FACTS.map(sentence), ""].join("\n");

const region = (page: Page) => page.getByRole("group", { name: "Inbox" });

/** The keys work once the page has put the focus there. */
async function openInbox(page: Page) {
  await page.goto("/inbox");
  await expect(region(page)).toBeFocused();
}

async function agentReads(request: APIRequestContext) {
  await remember(request, "shop", { "docs/handbook.md": HANDBOOK });
  for (const [subject, relation, object] of FACTS) {
    const evidence = sentence([subject, relation, object]);
    await propose(request, { subject, relation, object, evidence, scope: "shop" });
  }
}

test("nothing that an agent proposed counts yet", async ({ page, request }) => {
  await agentReads(request);
  await page.goto("/?q=Who+owns+the+checkout%3F");
  await expect(page.getByRole("status")).toContainText("passage");
  await expect(page.getByRole("status")).not.toContainText("fact");
});

test("twenty facts are reviewed with the keyboard and one signature", async ({ page }) => {
  await openInbox(page);
  const decided = (many: number) => expect(region(page)).toContainText(`${many} of 20 decided`);
  await decided(0);
  const shown = region(page).getByRole("article");
  await expect(shown).toContainText("Checkout runs on Kubernetes 1.34.");
  await expect(shown).toContainText("A program that calls itself Claude Code proposed this");
  await expectAccessible(page);

  // The first is right, the second is not, and the third needs other words.
  await page.keyboard.press("a");
  await decided(1);
  await page.keyboard.press("r");
  await decided(2);
  await page.keyboard.press("e");
  await expect(page.getByLabel("Subject")).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.type("two weeks");
  await page.keyboard.press("Enter");
  await decided(3);
  for (let many = 4; many <= 20; many++) {
    await page.keyboard.press("a");
    await decided(many);
  }

  await page.keyboard.press("s");
  const dialog = page.getByRole("dialog", { name: "What you sign" });
  await expect(dialog.getByRole("listitem")).toHaveCount(20);
  await expect(dialog).toContainText("Now it says: Checkout keeps carts for two weeks");
  await expect(dialog.getByRole("button", { name: "Sign with your passkey" })).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Nothing waits for you.")).toBeVisible();
});

test("a fact leads to the words that it rests on", async ({ page }) => {
  await page.goto("/?q=What+do+the+invoices+use+to+store+their+data%3F");
  const fact = page.getByRole("listitem").filter({ hasText: "Invoices are stored in Postgres 18" });
  await expect(fact).toContainText("Approved by Rina");
  await fact.getByRole("link").click();

  await expect(page.getByRole("heading", { level: 1 }).filter({ visible: true })).toHaveText(
    "Invoices are stored in Postgres 18",
  );
  await expect(page.getByText("Signed on")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "docs/handbook.md, line 6" }).click();

  const line = page.locator("#line-6");
  await expect(line).toHaveText("Invoices are stored in Postgres 18.");
  await expect(line).toBeInViewport();
  await expect(line).toHaveCSS("border-left-width", "4px");
});

test("a rejected fact is gone, and one in new words counts", async ({ page }) => {
  await page.goto("/?q=Checkout");
  const text = page.getByRole("region", { name: "What the agent reads" });
  await expect(text).toContainText("Checkout keeps carts for two weeks");
  await expect(page.getByRole("listitem").filter({ hasText: "is owned by" })).toHaveCount(0);
});

test("a new fact ends the old one, and the past stays as it was", async ({ page, request }) => {
  const old = await propose(request, {
    subject: "The shop",
    relation: "is hosted at",
    object: "Hetzner",
    evidence: "We rent two servers at Hetzner since January.",
    since: "2024-01-10",
  });
  await openInbox(page);
  await expect(region(page)).toContainText("Only the agent says this.");
  await page.keyboard.press("a");
  await page.keyboard.press("s");
  await signs(page, "The shop is hosted at Hetzner");

  await propose(request, {
    subject: "The shop",
    relation: "is hosted at",
    object: "Google Cloud",
    evidence: "The move to Google Cloud was finished on the first of June.",
    since: "2026-06-01",
    replaces: old,
  });
  await openInbox(page);
  await expect(region(page)).toContainText("It would replace");
  await page.keyboard.press("a");
  await page.keyboard.press("s");
  await signs(page, "The shop is hosted at Google Cloud", "The shop is hosted at Hetzner");
  await expect(page.getByText("Nothing waits for you.")).toBeVisible();

  const text = page.getByRole("region", { name: "What the agent reads" });
  await page.goto("/?q=Where+is+the+shop+hosted%3F");
  await expect(text).toContainText("The shop is hosted at Google Cloud (since 2026-06)");
  await expect(text).toContainText(`before: [${old}] The shop is hosted at Hetzner`);
  await page.getByLabel("As of").fill("2025-03-01");
  await page.getByRole("button", { name: "Recall" }).click();
  await expect(text).toContainText("The shop is hosted at Hetzner");
  await expect(text).not.toContainText("The shop is hosted at Google Cloud");
});

test("the graph goes back in time with the keyboard", async ({ page }) => {
  await page.goto("/graph");
  const facts = page.getByRole("list", { name: /facts? .*on \d/ });
  const row = (text: string) => facts.getByRole("listitem").filter({ hasText: text });
  await expect(row("Google Cloud")).toHaveCount(1);
  await expect(row("Hetzner")).toHaveCount(0);

  const slider = page.getByRole("slider");
  await slider.focus();
  await page.keyboard.press("Home");
  await expect(slider).toHaveAttribute("aria-valuetext", "2024-01-10");
  await expect(facts.getByRole("listitem")).toHaveCount(1);
  await expect(row("Hetzner")).toContainText("began");

  // First the day of the handbook, then the day of the move.
  await page.getByRole("button", { name: "Change after" }).click();
  await expect(slider).toHaveAttribute("aria-valuetext", "2026-03-04");
  await expect(facts.getByRole("listitem")).toHaveCount(20);
  await page.getByRole("button", { name: "Change after" }).click();
  await expect(slider).toHaveAttribute("aria-valuetext", "2026-06-01");
  await expect(row("Hetzner")).toContainText("ended");
  await expect(row("Google Cloud")).toContainText("began");

  await page.getByRole("combobox", { name: "Thing" }).fill("Checkout");
  await page.getByRole("button", { name: "Today" }).click();
  await expect(page.getByRole("heading", { name: "2 facts about Checkout" })).toBeVisible();
});

test("the graph fits every screen and can be read by everybody", ({ page }) =>
  expectFitsEveryScreen(page, "/graph", "Point at a line"));

test("the log knows who proposed and who decided", async ({ page }) => {
  await page.goto("/activity?kind=change");
  const log = page.getByRole("region", { name: "Log" });
  await expect(log).toContainText("Rina");
  await expect(log).toContainText("Claude Code");
  await expectAccessible(page);
});
