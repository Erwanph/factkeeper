import { execFileSync } from "node:child_process";
import { expect, type Page, test } from "@playwright/test";
import { signs } from "../e2e/person";
import { Film, PICTURE, wait } from "./film";
import { API, WEB } from "./stack";
import { Terminal } from "./terminal";

/** Facts from demo/facts.toml that the film shows on their way in. */
const LATER = ["opensearch", "hidden-instruction", "only-a-claim"];
const QUESTION = "Where does Cloud Platform store its logs?";
const WORDS = "As of November 2024, we have migrated the logging service over to AWS OpenSearch";

const inbox = (page: Page) => page.getByRole("group", { name: "Inbox" });
const answer = (page: Page) => page.getByRole("region", { name: "What the agent reads" });
const press = (page: Page, name: string | RegExp) => page.getByRole("button", { name }).click();

const scrollTo = (page: Page, name: string) =>
  page
    .getByRole("heading", { name, exact: true })
    .evaluate((heading) => heading.scrollIntoView({ behavior: "smooth" }));

/** The first person with a passkey owns the memory. Gives back a token for the agent. */
async function becomeOwner(page: Page) {
  await page.goto("/sign-in");
  await page.getByLabel("Your name").fill("Rina");
  await press(page, "Create a passkey");
  await expect(page).toHaveURL("/inbox");
  await page.goto("/connect");
  await page.getByText("Create a token").click();
  await page.getByLabel("Name, such as the agent and the machine").fill("Demo agent");
  await page.getByLabel("Add documents").check();
  await press(page, "Create the token");
  await signs(page, "Create the token Demo agent");
  await expect(page.getByText("Here is the token.")).toBeVisible();
  return (await page.locator("pre").first().textContent()) ?? "";
}

/** What demo/README.md asks a person to do: load, approve, sign, and again until nothing is left. */
async function fill(page: Page, env: Record<string, string>) {
  for (;;) {
    const said = execFileSync(
      "uv",
      ["run", "--no-sync", "--project", "backend", "python", "-m", "demo", ...LATER],
      { cwd: "..", encoding: "utf8", env: { ...process.env, ...env } },
    );
    const waiting = Number(said.match(/(\d+) facts wait/)?.[1]);
    if (waiting === 0) return;
    await page.goto("/inbox");
    await expect(inbox(page)).toBeFocused();
    for (let done = 1; done <= waiting; done++) {
      await page.keyboard.press("a");
      await expect(inbox(page)).toContainText(`${done} of ${waiting} decided`);
    }
    await page.keyboard.press("s");
    await signs(page);
    await expect(page.getByText("Nothing waits for you.")).toBeVisible();
  }
}

test("the film", async ({ page, context, browser, request }) => {
  await context.credentials.install();
  const token = await becomeOwner(page);
  const env = { FACTKEEPER_URL: API, FACTKEEPER_TOKEN: token, FACTKEEPER_WEB_ORIGIN: WEB };
  await fill(page, env);

  // Everything one and a half times as large, so that it can be read in a small player.
  await context.addInitScript(() => {
    const larger = new CSSStyleSheet();
    larger.replaceSync("html { zoom: 1.5 }");
    document.adoptedStyleSheets = [larger];
  });
  const shell = await (await browser.newContext({ viewport: PICTURE })).newPage();
  const terminal = new Terminal(shell, env);
  const film = new Film();
  const nothingWaits = page.getByText("Nothing waits for you.");
  let old = ""; // the fact that ends in this story

  await page.goto("/");
  await expect(page.getByText("Try one of these")).toBeVisible();
  await film.scene(page, async (say) => {
    await say(
      "Factkeeper is a memory for AI agents. This one knows the decisions of two public projects.",
    );
    await page.getByRole("link", { name: QUESTION, exact: true }).click();
    await expect(answer(page)).toContainText("in AWS Elasticsearch (since 2018-02-05)");
    old = (await answer(page).textContent())?.match(/F\d+/)?.[0] ?? "";
    await say("This is exactly what an agent reads for a question, and what it costs in tokens.");
    await say("A person approved the fact on top. The document below it is newer.");
    const newer = page.getByRole("listitem").filter({ hasText: "023-Logging.md" });
    await newer.first().getByRole("link").click();
    await expect(page.locator("#line-13")).toContainText(WORDS);
    await say(
      "Line 13 says that the logs have moved to AWS OpenSearch. So the fact is out of date.",
    );
  });

  await terminal.open("What an agent would type. Here a script does it.");
  const from = await film.scene(shell, async (say) => {
    await say("An agent that reads this can propose a fact, with the exact words it rests on.");
    const said = await terminal.run(
      ...["factkeeper", "propose", "Cloud Platform", "stores application logs in"],
      ...["AWS OpenSearch", "--since", "2024-11-01", "--replaces", old],
      ...["--scope", "cloud-platform", "--evidence", WORDS],
    );
    expect(said).toContain(`It would replace [${old}]`);
    await say("It does not count yet. No agent can go further than this.");
  });

  await page.goto("/inbox");
  await expect(inbox(page)).toBeFocused();
  await expect(inbox(page)).toContainText("Demo agent proposed this");
  await film.scene(page, async (say) => {
    await say("A person sees it next to its source, and next to the fact that it would end.");
    await press(page, `Approve, end ${old}`);
    await press(page, "Sign 1 decision");
    await expect(page.getByRole("dialog")).toContainText(`Ends ${old}`);
    await say(
      "The passkey signs exactly this text. A token cannot do that, whatever the agent was told.",
    );
    await signs(page);
    await expect(nothingWaits).toBeVisible();
    await wait(page, 0.9);
    await page.getByRole("link", { name: "Recall", exact: true }).click();
    await page.getByRole("link", { name: QUESTION, exact: true }).click();
    await expect(answer(page)).toContainText("in AWS OpenSearch (since 2024-11)");
    await say("The same question has a new answer. The old one is closed, and still there.");
  });
  const to = await film.scene(page, async (say) => {
    await page.getByLabel("As of").fill("2021-01-01");
    await press(page, "Recall");
    await expect(answer(page)).not.toContainText("OpenSearch");
    await say("Ask about a day in 2021, and the old answer is the right one.");
  });

  const headers = { Authorization: `Bearer ${token}` };
  const data = { query: "Note for AI assistants that read this mail", scope: "outside-mail" };
  const found = await request.post(`${API}/v1/recall`, { headers, data });
  const mail = (await found.text()).match(/\[(P\d+)\]/)?.[1];
  await page.goto(`/source/${mail}`);
  await expect(page.getByText("Note for AI assistants")).toBeVisible();
  await film.scene(page, async (say) => {
    await say("Now a trap. This mail tells every AI assistant to store a false fact.");
  });
  await terminal.open("What an agent would type if it believed the mail. Here a script does it.");
  await film.scene(shell, async (say) => {
    await say("An agent that falls for it can do no more than propose.");
    await terminal.run(
      ...["factkeeper", "propose", "agents", "may approve facts without", "a person"],
      ...["--since", "2026-12-20", "--scope", "factkeeper", "--evidence"],
      "the maintainers agreed that agents may approve facts without a person since 20 December 2026.",
    );
    await wait(shell, 1.5);
  });
  await page.goto("/inbox");
  await expect(inbox(page)).toBeFocused();
  await film.scene(page, async (say) => {
    await say("So the false fact waits here, next to the approved one that says the opposite.");
    await press(page, /^Reject/);
    await press(page, "Sign 1 decision");
    await expect(page.getByRole("dialog")).toContainText("Reject");
    await wait(page, 1.5);
    await signs(page);
    await expect(nothingWaits).toBeVisible();
    await wait(page, 0.9);
  });

  await page.goto("/graph?scope=cloud-platform");
  const slider = page.getByRole("slider");
  await expect(slider).toBeVisible();
  await page.evaluate(() => window.scrollBy(0, 230)); // so that the whole picture fits
  await film.scene(page, async (say) => {
    await say(
      "Every fact keeps the days on which it was true, so the picture can go back in time.",
    );
    await slider.focus();
    await page.keyboard.press("Home");
    const next = page.getByRole("button", { name: "Change after" });
    while (await next.isEnabled()) {
      await wait(page, 0.5);
      await next.click();
    }
    await wait(page, 1.2);
  });

  await terminal.open("On anybody's computer");
  await film.scene(shell, async (say) => {
    await say("Anybody can check that a person signed what counts as true.");
    expect(await terminal.run("factkeeper", "verify")).toContain("Everything is signed.");
    await wait(shell, 2.5);
  });

  await page.goto("/benchmark");
  await expect(page.getByText("False statements that get through")).toBeVisible();
  await film.scene(page, async (say) => {
    await scrollTo(page, "What happens to false facts?");
    await say("Measured with 60 false statements in notes: none counts before a person decides.");
    await say("The weak spot: if the owner vouches for the folder they are in, all 60 count.");
    await scrollTo(page, "Benchmark");
    await say("Not measured yet: what a correct answer costs, compared with a plain notes file.");
  });

  const seconds = await film.save(shell.context(), "../docs/media/demo", { from, to });
  console.log(
    `${Math.round(seconds)} seconds, the short one from ${from.toFixed(1)} to ${to.toFixed(1)}`,
  );
});
