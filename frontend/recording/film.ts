import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import type { BrowserContext, Page } from "@playwright/test";

export const PICTURE = { width: 1920, height: 1080 };
/** The words stand below the picture, so they never hide a part of it. */
const BAND = { width: PICTURE.width, height: 120 };
const FONTS = "node_modules/@fontsource-variable/ibm-plex-sans/files";
const MONO = "node_modules/@fontsource/ibm-plex-mono/files";

const inline = (file: string) =>
  `url(data:font/woff2;base64,${readFileSync(file).toString("base64")})`;
export const STYLE = `
  @font-face { font-family: Plex; font-weight: 100 700;
    src: ${inline(`${FONTS}/ibm-plex-sans-latin-wght-normal.woff2`)} }
  @font-face { font-family: Mono; src: ${inline(`${MONO}/ibm-plex-mono-latin-400-normal.woff2`)} }
  body { margin: 0; background: #14211a; color: #f8fbf7; font: 500 34px/1.3 Plex }`;

type Shown<What> = { what: What; seconds: number };
export type Say = (words: string) => Promise<void>;

/** 0 plays the story without time to read, to see whether it still works: FILM_PACE=0 npm run film */
const PACE = Number(process.env.FILM_PACE ?? 1);
export const wait = (page: Page, seconds: number) => page.waitForTimeout(seconds * PACE * 1000);

/** Joins what several pages showed into one film. Chrome only sends a frame when something moves. */
export class Film {
  private readonly frames: Shown<string>[] = [];
  private readonly words: Shown<string>[] = [];
  private readonly folder = resolve("test-results/film");
  private length = 0;

  constructor() {
    rmSync(this.folder, { recursive: true, force: true });
    mkdirSync(this.folder, { recursive: true });
  }

  /** Plays one scene. Gives back the second in the film at which it begins. */
  async scene(page: Page, play: (say: Say) => Promise<void>): Promise<number> {
    const seen: { file: string; at: number }[] = [];
    const said: { words: string; at: number }[] = [];
    const begin = performance.now();
    const say = async (words: string) => {
      said.push({ words, at: said.length ? performance.now() : begin });
      await wait(page, 0.9 + words.length * 0.048);
    };
    await page.screencast.start({
      size: PICTURE,
      quality: 92,
      fps: 25,
      onFrame: ({ data }) => {
        const file = join(this.folder, `${this.frames.length + seen.length}.jpg`);
        writeFileSync(file, data);
        seen.push({ file, at: seen.length ? performance.now() : begin });
      },
    });
    await page.screencast.showActions({
      duration: 800,
      style: {
        title: "display: none",
        point: "width: 44px; height: 44px; border-radius: 50%; background: rgb(23 96 63 / 35%)",
      },
    });
    await play(say);
    await page.screencast.stop();
    const end = performance.now();
    const lasts = (list: { at: number }[], index: number) =>
      ((list[index + 1]?.at ?? end) - (list[index]?.at ?? end)) / 1000;
    this.frames.push(...seen.map(({ file }, i) => ({ what: file, seconds: lasts(seen, i) })));
    this.words.push(...said.map(({ words }, i) => ({ what: words, seconds: lasts(said, i) })));
    const start = this.length;
    this.length += (end - begin) / 1000;
    return start;
  }

  /** Writes the film, and one part of it as an animated picture for the README. */
  async save(context: BrowserContext, target: string, part: { from: number; to: number }) {
    const page = await context.newPage();
    await page.setViewportSize(BAND);
    const bands: Shown<string>[] = [];
    for (const { what, seconds } of this.words) {
      const file = join(this.folder, `words-${bands.length}.png`);
      await page.setContent(
        `<style>${STYLE} p { margin: 0 144px; height: 120px; display: flex; align-items: center }
         </style><p></p>`,
      );
      await page.locator("p").evaluate((line, text) => {
        line.textContent = text;
      }, what);
      await page.evaluate(() => document.fonts.ready);
      await page.screenshot({ path: file });
      bands.push({ what: file, seconds });
    }
    await page.close();
    const film = `${target}.mp4`;
    ffmpeg(
      ...["-f", "concat", "-safe", "0", "-i", this.list("frames", this.frames)],
      ...["-f", "concat", "-safe", "0", "-i", this.list("words", bands)],
      "-filter_complex",
      `[0:v]fps=25,scale=${PICTURE.width}:${PICTURE.height}[a];[1:v]fps=25[b];[a][b]vstack=shortest=1,format=yuv420p`,
      ...["-c:v", "libx264", "-crf", "24", "-preset", "slow", "-tune", "stillimage"],
      ...["-movflags", "+faststart", film],
    );
    ffmpeg(
      ...["-ss", String(part.from), "-to", String(part.to), "-i", film, "-vf"],
      "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=48:stats_mode=diff[p];" +
        "[b][p]paletteuse=dither=none:diff_mode=rectangle",
      `${target}.gif`,
    );
    return this.length;
  }

  private list(name: string, shown: Shown<string>[]) {
    const file = join(this.folder, `${name}.txt`);
    const lines = shown.map(
      ({ what, seconds }) => `file '${what.replaceAll("\\", "/")}'\nduration ${seconds.toFixed(3)}`,
    );
    // The last one has to stand there twice, or its duration does not count.
    writeFileSync(file, [...lines, lines.at(-1)?.split("\n")[0]].join("\n"));
    return file;
  }
}

const ffmpeg = (...options: string[]) =>
  execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...options], {
    stdio: ["ignore", "inherit", "inherit"],
  });
