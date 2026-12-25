import { type BrowserContext, test as base, expect, type Page } from "@playwright/test";

/** What somebody carries from one test to the next: their session and their passkey. */
const pocket = (name: string) => `test-results/people/${name}.json`;

/** The counter in a passkey only ever rises, so it has to be kept after each use. */
export const keep = (context: BrowserContext, name: string) =>
  context.storageState({ path: pocket(name), credentials: true });

type Quiet = { quiet: void };

/** No test may leave an error behind in the console, such as a blocked script. */
export const test = base.extend<Quiet>({
  quiet: [
    async ({ page }, run) => {
      const said: string[] = [];
      page.on("pageerror", (error) => said.push(error.message));
      page.on("console", (message) => message.type() === "error" && said.push(message.text()));
      await run();
      expect(said).toEqual([]);
    },
    { auto: true },
  ],
});

/** The same, signed in as the owner that first.setup.ts made. */
export const asRina = test.extend({
  storageState: pocket("rina"),
  context: async ({ context }, run) => {
    await run(context);
    await keep(context, "rina");
  },
});

/** The window says in words what is about to happen, and the passkey signs exactly that. */
export async function signs(page: Page, ...said: string[]) {
  const dialog = page.getByRole("dialog", { name: "What you sign" });
  for (const words of said) await expect(dialog).toContainText(words);
  await dialog.getByRole("button", { name: "Sign with your passkey" }).click();
  await expect(dialog).toBeHidden();
}
