import { type Browser, expect } from "@playwright/test";
import { asRina as test, signs } from "./person";
import { API, compose, expectAccessible, propose, remember } from "./stack";

/** Somebody else, at a device of their own. */
async function somebody(browser: Browser) {
  const context = await browser.newContext();
  await context.credentials.install();
  return context.newPage();
}

test("an agent gets a token, asks with it, and loses it again", async ({ page, request }) => {
  await page.goto("/connect");
  await page.getByText("Create a token").click();
  await page.getByLabel("Name, such as the agent and the machine").fill("Claude Code on a laptop");
  await page.getByRole("button", { name: "Create the token" }).click();
  await signs(
    page,
    "Create the token Claude Code on a laptop",
    "which may recall, propose for 90 days",
  );
  const command = page.getByRole("region", { name: "Claude Code" }).locator("pre");
  const token = (await command.textContent())?.match(/Bearer (\S+)"/)?.[1];
  await expectAccessible(page);

  const ask = () =>
    request.post(`${API}/v1/recall`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { query: "Who owns the checkout?" },
    });
  expect((await ask()).status()).toBe(200);
  // The page looks for news by itself.
  await expect(page.getByRole("cell", { name: "Claude Code on a laptop" })).toBeVisible({
    timeout: 10_000,
  });

  await page.goto("/access");
  const programs = page.getByRole("region", { name: "Programs" });
  await programs.getByRole("button", { name: "Revoke" }).click();
  await signs(page, "Revoke the token Claude Code on a laptop");
  await expect(programs).toContainText("No program has a token or an account.");
  expect((await ask()).status()).toBe(401);
});

test("an account from the identity provider waits until the owner lets it in", async ({ page }) => {
  // tests/test_oauth.py in the backend has the way that leads here.
  compose(
    ...["exec", "-T", "db", "psql", "-U", "factkeeper", "-c"],
    `INSERT INTO access_requests (workspace_id, issuer, subject, client)
     SELECT id, 'https://id.example.com', 'user-2041', 'Claude Code' FROM workspaces`,
  );
  await page.goto("/access");
  const waiting = page.getByRole("region", { name: "Accounts that want in" });
  const code = await waiting.getByText(/^\w{4}-\w{4}$/).textContent();
  await expectAccessible(page);
  await waiting.getByLabel("Name it").fill("Rina's laptop");
  await waiting.getByLabel("It may propose facts").uncheck();
  await waiting.getByRole("button", { name: "Let it in" }).click();
  await signs(page, "Let Rina's laptop in", "which may recall until", `Account ${code}`);

  await expect(waiting).toBeHidden();
  const programs = page.getByRole("region", { name: "Programs" });
  await expect(programs).toContainText(`May search and read. Account ${code}`);
  await programs.getByRole("button", { name: "Revoke" }).click();
  await signs(page, "Revoke the token Rina's laptop");
});

test("somebody joins as a reader, looks, and is removed", async ({ page, browser, request }) => {
  await propose(request, {
    subject: "Prices",
    relation: "are checked every",
    object: "Monday",
    evidence: "Prices are checked every Monday.",
  });
  await page.goto("/access");
  await page.getByLabel("Name", { exact: true }).fill("Budi");
  await page.getByLabel("Role").selectOption("reader");
  await page.getByRole("button", { name: "Invite" }).click();
  await signs(page, "Invite Budi as reader");
  const link = await page.getByRole("status").locator("pre").textContent();

  const budi = await somebody(browser);
  await budi.goto(link ?? "");
  await expectAccessible(budi);
  await budi.getByRole("button", { name: "Create a passkey" }).click();
  await expect(budi).toHaveURL("/inbox");
  await expect(budi.getByText("As a reader you can look, but not decide.")).toBeVisible();
  await expect(budi.getByText("Prices are checked every Monday").first()).toBeVisible();
  await expect(budi.getByRole("button", { name: /Approve|Reject|Sign/ })).toHaveCount(0);
  await budi.keyboard.press("a");
  await expect(budi.getByText("approve", { exact: true })).toHaveCount(0);

  // The link worked once.
  const third = await somebody(browser);
  await third.goto(link ?? "");
  await third.getByRole("button", { name: "Create a passkey" }).click();
  await expect(third.getByRole("alert").filter({ hasText: "invitation" })).toBeVisible();

  await page.reload();
  const row = page.getByRole("region", { name: "People" }).getByRole("listitem");
  await row.filter({ hasText: "Budi" }).getByRole("button", { name: "Remove" }).click();
  await signs(page, "Revoke the member Budi");
  await budi.reload();
  await expect(budi).toHaveURL(/sign-in/);
  await budi.context().close();
  await third.context().close();
});

test("the owner says who wrote a folder, and can take it back", async ({ page, request }) => {
  await remember(request, "meetings", { "monday.md": "The team meets every Monday at nine." });
  await page.goto("/access");
  const folders = page.getByRole("region", { name: "Folders" }).getByRole("listitem");
  const folder = folders.filter({ hasText: "meetings" });
  await folder.getByRole("button", { name: "I wrote it" }).click();
  await signs(page, "What a model reads in it counts.");
  await expect(folder).toContainText("An owner wrote it.");
  await folder.getByRole("button", { name: "I did not write it" }).click();
  await signs(page, "waits for a person");
  await expect(folder).toContainText("Nobody has said who wrote it.");
});

test("a visitor can only look at the inbox, until a passkey opens it", async ({
  page,
  request,
}) => {
  await propose(request, {
    subject: "Refunds",
    relation: "take",
    object: "three days",
    evidence: "Refunds take three days since March.",
  });
  await page.goto("/access");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await page.goto("http://127.0.0.1:3190/inbox");
  const inbox = page.locator("main");
  await inbox.getByRole("button", { name: "Refunds take three days" }).click();
  await expect(inbox).toContainText("Refunds take three days since March.");
  await expect(inbox).toContainText("You can look around.");
  await expect(inbox.getByRole("button", { name: /Approve|Reject|Sign/ })).toHaveCount(0);
  await expectAccessible(page);
  // At this address a passkey would not work, so the page leads to the other one.
  await inbox.getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL("/sign-in?next=%2Finbox");
  await page.getByRole("button", { name: "Sign in with a passkey" }).click();
  await expect(page).toHaveURL("/inbox");
  await expect(page.getByRole("link", { name: "Rina" })).toBeVisible();
});
