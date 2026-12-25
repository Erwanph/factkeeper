import { defineConfig } from "@playwright/test";
import { PICTURE } from "./recording/film";
import { WEB } from "./recording/stack";

// Not a test. It plays the demo on a stack of its own, and makes docs/media/ from it: npm run film
export default defineConfig({
  testDir: "recording",
  testMatch: "demo.ts",
  globalSetup: "./recording/stack.ts",
  timeout: 600_000,
  reporter: "list",
  use: {
    channel: "chrome",
    baseURL: WEB,
    viewport: PICTURE,
    colorScheme: "light",
    actionTimeout: 10_000,
  },
});
