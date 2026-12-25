import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { Page } from "@playwright/test";
import { STYLE, wait } from "./film";

/** A picture of a terminal. The commands really run, and what they print is really theirs. */
export class Terminal {
  constructor(
    private readonly page: Page,
    private readonly env: Record<string, string>,
  ) {}

  async open(title: string) {
    await this.page.setContent(`<style>${STYLE}
      body { background: #dfe9de; height: 100vh; display: grid; place-items: center }
      main { width: 1632px; background: #14211a; border-radius: 12px; overflow: hidden }
      h1 { margin: 0; padding: 14px 32px; background: #22342a; color: #9db3a5; font: 26px/1.3 Plex }
      pre { margin: 0; padding: 32px; min-height: 620px; font: 27px/1.55 Mono; white-space: pre-wrap }
      b { font-weight: 400; color: #86d3a6 }
    </style><main><h1></h1><pre></pre></main>`);
    await this.page.locator("h1").evaluate((line, text) => {
      line.textContent = text;
    }, title);
    await this.page.evaluate(() => document.fonts.ready);
  }

  /** Types a command, runs it, and shows what it says. */
  async run(...command: string[]): Promise<string> {
    const shown = command.map((word) => (/^[\w./-]+$/.test(word) ? word : `"${word}"`)).join(" ");
    await this.write("$ ", true);
    for (const piece of shown.match(/.{1,3}/gs) ?? []) {
      await this.write(piece);
      await wait(this.page, 0.028);
    }
    const { stdout } = await promisify(execFile)(
      "uv",
      ["run", "--no-sync", "--project", "../backend", ...command],
      { env: { ...process.env, ...this.env } },
    );
    await this.write(`\n${stdout.trimEnd()}\n\n`);
    return stdout;
  }

  private write(text: string, prompt = false) {
    return this.page.locator("pre").evaluate(
      (screen, [words, bright]) => {
        const part = document.createElement(bright ? "b" : "span");
        part.textContent = words;
        screen.append(part);
      },
      [text, prompt] as const,
    );
  }
}
